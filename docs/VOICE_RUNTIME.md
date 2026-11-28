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
- **Workers** (`agent-runtime/`) hold no state. Each one fetches its job and reports `ringing` → `answered` → `ended` (with transcript, summary, captured answers, sentiment, per-model usage and latency p50/p95). Those reports go through the same `apply_snapshot` path as every engine, so a call settles exactly once.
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
4. Open **Call processes → Test** in the portal and talk to the agent.

Running the worker outside Docker:

```
cd agent-runtime
python -m venv venv && venv/bin/pip install -r requirements-dev.txt
venv/bin/python -m livekit.agents download-files
venv/bin/python -m livekit.agents start runtime/main.py --dev
venv/bin/python -m pytest
```

Scale with `docker compose up --scale agent=N`. LiveKit balances sessions across workers by load.

## Phone numbers

- **Outbound.** A number on an organisation's carrier trunk (for example CrazyTel) dials through that trunk using the trunk's own credentials. Any other number dials through `LIVEKIT_SIP_OUTBOUND_TRUNK_ID`.
- **Inbound.** Point the carrier's DID at the SIP gateway (port 5060). On LiveKit, create an inbound trunk for those numbers and a dispatch rule that dispatches agent `voice-agent` into an individual room per call. The worker reads the dialled number and asks the API which agent answers. Only numbers whose inbound policy is AI are answered.

## Not built yet (next phases)

- Warm hand-off: transfer is cold (SIP REFER) today. Warm destinations are refused at save time rather than silently downgraded.
- Call recording to S3 (LiveKit Egress).
- Voicemail detection.
- Speech catalogue under platform accounts (Standard/Pro/Ultra tiers), replacing per-tenant ElevenLabs keys.
- Removing provider names from customer-facing copy.
- Cost per call computed from `usage`.
- An admin screen for provider health.
