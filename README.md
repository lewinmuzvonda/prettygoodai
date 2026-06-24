# Patient Simulator Voice Bot

An automated outbound voice bot that calls PGAI's **Athena** medical front-desk agent,
role-plays a realistic **patient** over a speech-to-speech connection, records and transcribes
each call, and produces a grounded **bug report** on the agent's behaviour.

- **Caller (patient):** OpenAI Realtime API (`gpt-realtime-2`) — native VAD, turn-taking, barge-in.
- **Telephony:** Twilio Programmable Voice + bidirectional Media Streams (μ-law passthrough).
- **Analysis:** dual-channel recording → per-speaker Whisper transcript → LLM-as-judge → `bug_report.md`.

Only one number is ever dialled — the assessment line `+1-805-439-8008` (enforced by an allowlist).
Personas are entirely synthetic (fake names/DOBs/meds); no real patient data is used.

---

## Setup

Requires Python 3.11+, `ffmpeg`, and a public tunnel (ngrok or cloudflared).

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        # then fill in the values (see below)
```

`ffmpeg` (for mp3/ogg + channel splitting):

```bash
brew install ffmpeg         # macOS
```

### Environment (`.env`)

| Variable | Meaning |
|----------|---------|
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | Twilio credentials |
| `TWILIO_FROM_NUMBER` | the single voice-capable caller number (E.164) |
| `OPENAI_API_KEY` | OpenAI key with Realtime access |
| `REALTIME_MODEL` | `gpt-realtime-2` (fallback `gpt-realtime`) |
| `REALTIME_VOICE` | `marin` / `cedar` / `alloy` |
| `JUDGE_MODEL` | text model for the bug judge (e.g. `gpt-4.1`) |
| `TRANSCRIBE_MODEL` | `whisper-1` (per-channel transcription) |
| `PUBLIC_WS_URL` | `wss://<tunnel-host>/media-stream` |
| `ASSESSMENT_NUMBER` | `+18054398008` — the only dialable destination |
| `BRIDGE_PORT` | local port for the bridge (default 5050) |
| `MAX_CALL_SECONDS` | hard per-call cap (default 240) |

---

## Run

**1. Verify everything is wired up** (checks env, allowlist, the OpenAI Realtime handshake,
and Twilio — costs nothing):

```bash
python run.py preflight
```

**2. Start a public tunnel** to the bridge port and put its `wss://…/media-stream` URL into
`PUBLIC_WS_URL`:

```bash
# either
ngrok http 5050
# or (no account needed)
cloudflared tunnel --url http://localhost:5050
```

**3. Place calls.** The `--with-server` flag runs the bridge in-process, so this is a single
command:

```bash
python run.py call --scenarios mvp --with-server      # the 10 MVP scenarios
python run.py call --scenarios all --with-server      # all 14 scenarios
python run.py call --scenarios hours_sunday_probe --with-server   # one scenario
```

Calls run **sequentially** (one live call at a time) to keep audio clean and cost predictable.

> Prefer two terminals? Run `python run.py serve` in one and `python run.py call --scenarios mvp`
> in the other.

**4. Transcribe + judge + build the bug report:**

```bash
python run.py analyze
```

This fetches each call's dual-channel recording, writes `artifacts/transcripts/transcript-NN.txt`
(+ `.json`), runs the judge per call, and writes `docs/bug_report.md`. (Add `--analyze` to the
`call` command to do this automatically right after the batch.)

`python run.py list` prints the scenario catalogue.

---

## Outputs

```
artifacts/
  recordings/    <tag>.wav / .mp3 / .ogg  (+ per-channel .patient.wav / .agent.wav)
  transcripts/   transcript-NN.txt / .json   (canonical, submitted)
                 <tag>.live.txt / .json        (live, from Realtime events)
  raw_events/    <tag>.jsonl                   (per-call Realtime event dump)
  calls/         <tag>.call.json / .bridge.json
docs/
  bug_report.md  architecture.md
```

## Cost & safety

Sequential 1–3 min calls at ~$0.25/min of Realtime audio plus a few cents of Twilio and
transcription — a 15-call batch lands around $8–9, well under $20. The bridge enforces a hard
max-call duration; the orchestrator refuses to dial anything except the assessment line.
