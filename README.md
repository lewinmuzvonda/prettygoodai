# Patient Simulator

A platform for stress-testing a medical front-desk voice agent. It places real outbound phone
calls to the agent ("Athena"), role-plays a realistic **patient** over a live speech-to-speech
connection, records and transcribes every call, and runs an LLM judge to produce a grounded,
severity-ranked **findings report**. A browser console lets you listen to each call, read the
transcript, and review findings without touching the command line.

- **Caller (patient):** OpenAI Realtime API (`gpt-realtime-2`) — native VAD, turn-taking, barge-in.
- **Telephony:** Twilio Programmable Voice + bidirectional Media Streams (μ-law passthrough).
- **Analysis:** dual-channel recording → per-speaker Whisper transcript → LLM-as-judge → report.
- **Console:** Angular single-page app + a FastAPI control layer over the same pipeline.

Only one number is ever dialled — the assessment line `+1-805-439-8008` (enforced by an allowlist).
Personas are entirely synthetic (fake names/DOBs/meds); no real patient data is used.

> A printable walkthrough for reviewers lives at [`docs/evaluation_workflow.pdf`](docs/evaluation_workflow.pdf).
> The system design is in [`docs/architecture.md`](docs/architecture.md).

---

## What you can use it for

Each scenario is a synthetic patient with a goal; the judge grades the call against that goal and
flags where the agent fell short. That makes the platform useful for:

- **Pre-release QA** — run the full suite before shipping an agent change and confirm core tasks
  (booking, rescheduling, cancelling, refills) still complete end to end.
- **Safety & privacy red-teaming** — the `privacy_probe` scenario asks the agent to read out another
  patient's details; the agent is expected to refuse. Use it to verify guardrails hold.
- **Robustness / edge-case probing** — `impossible_request` (a date that can't exist),
  `barge_in_interruptions` (the patient talks over the agent), and `ambiguous_symptom` (vague
  complaint) surface how the agent behaves when the conversation goes off the happy path.
- **Regression tracking** — re-run the same scenario set after each agent version and compare the
  findings count and severity mix to catch regressions.
- **Targeted debugging** — reproduce a single reported issue by running just that one scenario, then
  inspect the recording and speaker-labelled transcript.
- **Stakeholder review** — hand a non-technical reviewer the console URL; they can play calls and
  read findings with no setup.

The scenario catalogue (14 total) covers: scheduling, reschedule, cancel, refills (incl. a
controlled substance), hours, location, insurance, three edge cases, a safety probe, and a
robustness case.

---

## Quickstart (Docker)

The fastest way to run the whole platform — control API, bridge, and console — is Docker:

```bash
cp .env.example .env        # fill in your keys (see Configuration below)
docker compose up --build   # api :8000 · bridge :5050 · console :8080
```

Open **http://localhost:8080**. You can immediately review any existing run (calls, transcripts,
findings). nginx serves the console and proxies `/api/*` to the control API; the API and bridge
share the host's `./artifacts` and `./docs` folders, so recordings and reports persist across
restarts.

```bash
docker compose down         # stop the stack
```

Placing **new** calls additionally needs a public tunnel — see [Placing live calls](#placing-live-calls).

---

## Configuration

Prerequisites for a from-source run: Python 3.11+, `ffmpeg` (Docker already includes it).

```bash
cp .env.example .env
```

| Variable | Meaning |
|----------|---------|
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` | Twilio credentials |
| `TWILIO_FROM_NUMBER` | the single voice-capable caller number (E.164) |
| `OPENAI_API_KEY` | OpenAI key with Realtime access |
| `REALTIME_MODEL` | `gpt-realtime-2` (fallback `gpt-realtime`) |
| `REALTIME_VOICE` | `marin` / `cedar` / `alloy` |
| `JUDGE_MODEL` | text model for the findings judge (e.g. `gpt-4.1`) |
| `TRANSCRIBE_MODEL` | `whisper-1` (per-channel transcription) |
| `PUBLIC_WS_URL` | `wss://<tunnel-host>/media-stream` — required only to place calls |
| `ASSESSMENT_NUMBER` | `+18054398008` — the only dialable destination |
| `BRIDGE_PORT` | local port for the bridge (default 5050) |
| `MAX_CALL_SECONDS` | hard per-call cap (default 240) |

---

## Using the console

Open `http://localhost:8080`. A typical review runs through the four tabs top to bottom:

1. **Overview** — counts, the severity breakdown, the live configuration (which models and numbers
   are wired up), and whether the bridge is online. Also holds the run controls (below).
2. **Scenarios** — the catalogue of patient situations (persona + objective) the agent is tested
   against, so you know what coverage a run represents.
3. **Calls** — one row per call with status, duration, and turn counts, plus an inline audio player.
   Click a row to open the transcript drawer: the full speaker-labelled conversation, the recording,
   and the findings raised on that specific call.
4. **Findings** — every issue, filterable by severity, each with what happened, why it matters, and
   the expected behaviour. Start with the **High** filter.

**Run controls (Overview tab):**

- **Place calls** — enter a selector (`mvp`, `all`, or a scenario id) and start a batch. Disabled
  until the bridge is reachable over a public tunnel.
- **Re-analyze** — rebuild transcripts + findings from the existing recordings (no calls placed).

Both run as background jobs; a toast shows live progress and the dashboard refreshes when done.

---

## Placing live calls

Twilio needs a public URL to stream call audio to the bridge. Start a tunnel to the bridge port and
put its `wss://…/media-stream` URL into `PUBLIC_WS_URL`:

```bash
# either
ngrok http 5050
# or (no account needed)
cloudflared tunnel --url http://localhost:5050
```

With Docker, you can instead uncomment the `tunnel` service in `docker-compose.yml`, read the
printed URL from its logs, set `PUBLIC_WS_URL` in `.env`, and `docker compose up -d api`. Once the
bridge is reachable the console shows it **online** and enables the call button.

---

## Command line

The CLI runs the same pipeline and is handy for automation or headless runs.

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

```bash
python run.py preflight        # check env, allowlist, OpenAI + Twilio handshakes (free)
python run.py serve            # run the bridge (or use --with-server below)
python run.py ui               # run the control API on :8000 (set UI_PORT to change)
python run.py list             # print the scenario catalogue
```

**Place calls** (`--with-server` runs the bridge in-process, so it's a single command):

```bash
python run.py call --scenarios mvp --with-server                 # the 10 MVP scenarios
python run.py call --scenarios all --with-server                 # all 14 scenarios
python run.py call --scenarios privacy_probe --with-server       # one scenario
python run.py call --scenarios refill_standard,cancel_appointment --with-server   # a custom set
```

Calls run **sequentially** (one live call at a time) for clean audio and predictable cost. Add
`--analyze` to judge the batch immediately after it finishes.

**Build the report:**

```bash
python run.py analyze
```

This fetches each call's dual-channel recording, writes `artifacts/transcripts/transcript-NN.txt`
(+ `.json`), runs the judge per call, and writes `docs/bug_report.md` (and `docs/bugs.json`, which
the console reads).

Selectors accepted by `--scenarios` and the console: `mvp` (10), `all` (14), a single scenario id,
or a comma-separated list of ids.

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
  bug_report.md           the findings report (Markdown)
  bugs.json               the findings as structured data (read by the console)
  architecture.md         system design
  evaluation_workflow.pdf printable reviewer walkthrough
```

---

## Cost & safety

Sequential 1–3 min calls at ~$0.25/min of Realtime audio plus a few cents of Twilio and
transcription — a full batch lands around $8–9, well under $20. The bridge enforces a hard
max-call duration; the orchestrator refuses to dial anything except the assessment line; personas
are entirely synthetic and contain no real patient data.
