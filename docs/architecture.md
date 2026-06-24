# Architecture

The bot places outbound calls to PGAI's Athena line with Twilio Programmable Voice and
bridges the call's audio, over a bidirectional Media Streams WebSocket, into the OpenAI
Realtime API (`gpt-realtime-2`). The Realtime model *is* the patient: it hears Athena as
conversational input and speaks the patient's side as audio output, with server-side VAD
handling turn-taking and interruptions. We chose a speech-to-speech model rather than a
stitched STT→LLM→TTS pipeline because the single hardest requirement is a lucid, low-latency,
natural conversation — S2S removes the per-turn transcription/synthesis latency and gives
better pacing and barge-in behaviour for free. Each scenario (persona + objective + edge
behaviours + expected-agent rubric) is injected into the session's instructions; the model
ends the call via an `end_call` function when the objective is met or blocked.

Recording, transcription, and analysis are deliberately offline and simple. Twilio records
each call in dual-channel mode, so the two speakers are already separated; we transcode to
mp3/ogg and transcribe each channel into a speaker-labelled, timestamped transcript. An
LLM-as-judge then reads each transcript against that scenario's expected-behaviour spec and a
fixed bug taxonomy, emitting grounded, severity-ranked issues (citing exact lines) that are
compiled into the bug report. Everything runs from a laptop behind a public tunnel — no
production infrastructure — because the challenge values working calls and clear thinking
over scale.

## Critical role inversion

We are the caller; Athena is the callee and greets first. In the Realtime session the patient
persona is the *assistant* and Athena's incoming audio is the *input*. The session is therefore
configured **not** to auto-greet — server VAD picks up Athena's greeting and the persona reacts
(a fallback opener fires only if the line stays silent for `SILENCE_TIMEOUT_SECONDS`). This is
the opposite of the usual inbound Twilio tutorials, where the AI greets first.

## Audio path (per call)

```
Scenario Engine ── Orchestrator (Twilio REST: calls.create + dual-channel recording)
        │  TwiML <Connect><Stream url=PUBLIC_WS_URL><Parameter scenario_id/></Stream>
        ▼
Twilio Voice  ──μ-law (audio/pcmu, 8kHz)──►  FastAPI /media-stream  ──►  OpenAI Realtime
   (Athena leg) ◄──────────────── patient audio ◄────────────────────  (patient persona)
        │  recording URL + live transcript (Realtime events)
        ▼
Fetch dual-channel WAV → ffmpeg mp3/ogg + split channels → per-channel Whisper transcript
        → LLM-as-judge (vs expected_agent_behaviour + taxonomy) → bugs.json → bug_report.md
```

Audio is G.711 μ-law on both sides, so Twilio's media frames pass straight through to the
Realtime API and back with no resampling. Barge-in is handled with the standard mark-based
truncation: when Athena starts speaking over the patient, the bridge truncates the in-flight
assistant item in the Realtime session and sends Twilio a `clear` to flush queued playback.
