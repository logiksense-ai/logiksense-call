"""Worker entrypoint.

Run with ``python -m livekit.agents start runtime/main.py`` (production) or
``... start runtime/main.py --dev`` (local). The worker registers under
``LIVEKIT_AGENT_NAME`` and receives only sessions explicitly dispatched to it.

Two ways a session arrives:

* **Dispatched by the control plane** (outbound calls, browser tests): the job
  metadata names the session, and the worker fetches it.
* **Dispatched by a SIP dispatch rule** (inbound calls): there is no session
  yet, so the worker reads the dialled and calling numbers off the phone leg
  and asks the control plane which agent answers.
"""
from __future__ import annotations

import json
import logging

from livekit import rtc
from livekit.agents import AgentServer, JobContext, JobProcess

from runtime import job as job_module, pipeline
from runtime.config import get_settings
from runtime.control_plane import ControlPlane, ControlPlaneError
from runtime.conversation import Conversation

logger = logging.getLogger("runtime")


def prewarm(proc: JobProcess) -> None:
    """Load what every conversation needs once per process, not per call."""
    from livekit.plugins import silero

    proc.userdata["vad"] = silero.VAD.load()


server = AgentServer(setup_fnc=prewarm)


@server.rtc_session(agent_name=get_settings().agent_name)
async def entrypoint(ctx: JobContext) -> None:
    settings = get_settings()
    for problem in pipeline.check(settings):
        logger.error("worker_misconfigured %s", problem)

    try:
        metadata = json.loads(ctx.job.metadata or "{}")
    except json.JSONDecodeError:
        metadata = {}
    reference = metadata.get("session") if isinstance(metadata, dict) else None

    async with ControlPlane(settings, worker_id=ctx.worker_id) as control:
        contact_identity = None
        try:
            if reference:
                document = await control.fetch_session(reference)
                await ctx.connect()
            else:
                await ctx.connect()
                caller = await ctx.wait_for_participant(kind=rtc.ParticipantKind.PARTICIPANT_KIND_SIP)
                contact_identity = caller.identity
                document = await control.open_inbound(
                    called=caller.attributes.get("sip.trunkPhoneNumber", ""),
                    caller=caller.attributes.get("sip.phoneNumber", ""),
                )
            job = job_module.parse(document)
        except (ControlPlaneError, job_module.JobError) as exc:
            # Nothing to run: the control plane refused (expired, already taken,
            # not our number) or sent a shape this worker does not understand.
            logger.warning("session_not_started reference=%s error=%s", reference, exc)
            if reference and isinstance(exc, job_module.JobError):
                await control.report(reference, {"type": "failed", "ended_reason": "runtime-error", "error": str(exc)})
            if not reference:
                # An inbound caller is already on the line; do not leave them in silence.
                await ctx.delete_room()
            ctx.shutdown(reason="session not started")
            return

        ctx.log_context_fields = {"session": job.reference, "kind": job.kind}
        conversation = Conversation(ctx, job, control, settings, contact_identity=contact_identity)
        await conversation.run(ctx.proc.userdata.get("vad"))
        # Keep the control-plane client open until the final report is sent.
        await conversation.wait_until_reported()
