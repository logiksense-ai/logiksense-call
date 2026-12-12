# Built-in voice engine

Our own conversation engine, so calls no longer depend on Vapi or SignalWire. Those stay available as engines and as a hidden fallback; customers see one product.

## How it fits

```
browser test ─┐                         ┌─ STT  (Deepgram → Cartesia)
carrier SIP ──┼─► LiveKit ◄─► agent worker ├─ LLM  (OpenAI → Anthropic)
outbound dial ┘   (media)   (agent-runtime) └─ TTS  (ElevenLabs → Cartesia)
                                │  ▲
              signed runtime API │  │ job (agent, dial plan, trunk credential)
                                ▼  │
                          backend (control plane)
```

- **Backend** (`app/providers/platform.py`) is one more `VoiceProvider`. Campaigns, single calls, reconciliation and billing reach it through the registry like any other engine.
- **Each conversation is a `runtime_sessions` row.** The row is written *before* the worker is dispatched, so the worker's first fetch can't race the database. Carrier secrets are never stored in it; they're decrypted only into the worker's response.
- **Workers** (`agent-runtime/`) hold no state. Each one fetches its job and reports `ringing` → `answered` → `ended` (with transcript, summary, structured output answers, sentiment, per-model usage and latency p50/p95). Those reports go through the same `apply_snapshot` path as every engine, so a call settles exactly once.
- **Every worker request is signed** with HMAC-SHA256 over timestamp, method, path and body (5-minute window).
- **Provider failover.** Each stage (STT, LLM, TTS) is a chain that follows the configured order. A provider with no key is skipped, and the SDK's fallback adapter switches providers mid-call when one fails.
- **Failure handling:**
  - A session no worker claims within 90 seconds resolves as a failed call (`runtime-unavailable`).
  - A worker that dies mid-call is detected once the call is past its maximum duration (`runtime-lost`).
  - In both cases the credit hold is released.

## Run it locally

1. In the root `.env`, set `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` and `RUNTIME_SHARED_SECRET` (see `.env.example`).
2. `docker compose up -d livekit livekit-sip agent` (or the whole stack).
3. In `agent-runtime/.env`, set at least one key per stage: STT, LLM, TTS.
4. Open **Assistants → Talk to assistant** in the portal and talk to the agent.

Running the worker outside Docker:

```
cd agent-runtime
python -m venv venv && venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m livekit.agents download-files
venv/bin/python -m livekit.agents start runtime/main.py --dev
venv/bin/python -m pytest
```

Scale with `docker compose up --scale agent=N`. LiveKit balances sessions across workers by load.

## Recordings

Answered calls (not browser tests) are recorded as two-channel AAC: agent on the left channel, caller on the right.

1. When the worker reports `answered`, the API asks LiveKit Egress to record the room straight to the bucket. The storage credentials go with that request, so the recorder holds none of its own.
2. When the room closes, the recorder finishes the file and LiveKit sends a signed `egress_ended` webhook to `/api/v1/webhooks/engine`. Only then does the call get `recording_key`.
3. Playback and download go through `/api/v1/calls/{id}/recording` on a signed, expiring link. The bucket is never exposed to the browser.
4. The worker hourly deletes recordings past the organisation's retention period. The call and its transcript are kept.

Organisations control three settings under Settings → Call recording: whether calls are recorded, the announcement the agent says after its greeting (standard wording by default), and how long recordings are kept.

**Production (Cloudflare R2):**

1. Create a bucket. For Australia, set the location hint to Oceania.
2. Create an R2 API token with Object Read & Write on that bucket only.
3. In `backend/.env`, set:
   - `RECORDING_STORAGE_ENDPOINT=https://<account-id>.r2.cloudflarestorage.com`
   - `RECORDING_STORAGE_BUCKET`, `RECORDING_STORAGE_ACCESS_KEY` and `RECORDING_STORAGE_SECRET_KEY`
4. Run the `egress` compose service.

Recording stays off until all four storage values are set.

## Phone numbers

- **Outbound.** A number on an organisation's carrier trunk (for example CrazyTel) dials through that trunk using the trunk's own credentials. Any other number dials through `LIVEKIT_SIP_OUTBOUND_TRUNK_ID`.
- **Inbound.** Point the carrier's DID at the SIP gateway (port 5060). On LiveKit, create an inbound trunk for those numbers and a dispatch rule that dispatches agent `voice-agent` into an individual room per call. The worker reads the dialled number and asks the API which agent answers. Only numbers whose inbound policy is AI are answered.

## Not built yet (next phases)

- Warm transfer: transfer is cold (SIP REFER) today. Warm destinations are refused at save time rather than silently downgraded.
- Voicemail detection.
- Speech catalogue under platform accounts (Standard/Pro/Ultra tiers), replacing per-tenant ElevenLabs keys.
- Removing provider names from customer-facing copy.
- Cost per call computed from `usage`.
- An admin screen for provider health.
