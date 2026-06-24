# Changelog

Evidence of iteration — pilot calls → tuning → batch.

## Build

- Initial scaffold: scenario engine, Twilio⇄OpenAI Realtime bridge, orchestrator, analysis pipeline.
- Realtime session built on the **GA** interface (no `OpenAI-Beta` header; `session.type:"realtime"`;
  audio nested under `session.audio.{input,output}` with `{"type":"audio/pcmu"}`; GA event names
  `response.output_audio.delta` / `response.output_audio_transcript.done`). Confirmed the live
  handshake succeeds with `gpt-realtime-2`.
- Bridge configured **not** to auto-greet (role inversion): server VAD reacts to Athena's greeting,
  with a fallback opener after `SILENCE_TIMEOUT_SECONDS` of silence.
- Barge-in handled with mark-based truncation (`conversation.item.truncate` + Twilio `clear`).

## Tuning log

- **First pilot call crashed the bridge** (`TypeError: 'WebSocketClientProtocol' object does
  not support the asynchronous context manager protocol`). Cause: awaited `websockets.connect()`
  and then used `async with` on the resulting protocol. Fix: use the un-awaited `Connect` object
  as the context manager (`async with _openai_connect() as openai_ws`). Twilio reached the tunnel
  and opened the WS fine — the bug was purely ours.
- Hardened the task lifecycle: switched the two relay coroutines to
  `asyncio.wait(FIRST_COMPLETED)` + cancel-the-other, so the OpenAI reader stops the moment
  Twilio hangs up (no hang waiting on a half-closed socket).
- **Persona wasn't loading.** Raw events showed `Missing required parameter: 'session.type'`
  on the second (instructions-only) `session.update` — the GA API requires `session.type` on
  *every* update, not just the first. Without it the call used the generic prompt instead of
  the scenario persona. Fix: include `"type": "realtime"` in the partial update too. Verified
  against the real Realtime API with a local Twilio simulator (no telephony cost).

- **Persona hung up too early on a couple of calls** (`end_call` fired ~16s in, right after
  Athena's greeting, before the patient stated their request — 0 patient turns). Tightened the
  persona prompt and the `end_call` tool description so the model only ends *after* it has made
  its request and gotten a clear answer, and treats a wrong-name greeting as something to
  correct rather than a reason to hang up. Re-ran the affected scenario; full conversation.
- `server_vad.silence_duration_ms` starts at **700ms** and `threshold` at **0.55** to avoid
  clipping Athena's turns; tune during the pilot checkpoint.
