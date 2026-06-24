import asyncio
import base64
import json
import time
from pathlib import Path

import websockets
from fastapi import FastAPI, WebSocket
from fastapi.responses import JSONResponse
from starlette.websockets import WebSocketDisconnect

from . import config
from .persona import END_CALL_TOOL, Scenario, get_scenario

app = FastAPI()

LOG_SKIP_VERBOSE = {
    "response.output_audio.delta",
    "response.output_audio_transcript.delta",
    "input_audio_buffer.append",
}


def _now_anchor(start: float) -> str:
    secs = max(0, int(time.monotonic() - start))
    return f"{secs // 60:02d}:{secs % 60:02d}"


class CallSession:
    """Per-call state plus the artifact writers shared across both relay tasks."""

    def __init__(self, scenario: Scenario | None, tag: str):
        self.scenario = scenario
        self.tag = tag
        self.call_sid = ""
        self.stream_sid = ""
        self.started = time.monotonic()
        self.agent_spoke = False
        self.end_requested = False
        self.end_reason = ""
        self.turns: list[dict] = []
        self.raw_path = config.RAW_EVENTS_DIR / f"{tag}.jsonl"
        self._raw = self.raw_path.open("w")

    def log_raw(self, source: str, event: dict):
        etype = event.get("type") or event.get("event")
        if etype in LOG_SKIP_VERBOSE:
            return
        record = {"src": source, "t": _now_anchor(self.started), "type": etype}
        if etype == "error":
            record["error"] = event.get("error")
        self._raw.write(json.dumps(record) + "\n")
        self._raw.flush()

    def add_turn(self, speaker: str, text: str):
        text = (text or "").strip()
        if not text:
            return
        self.turns.append({"t": _now_anchor(self.started), "speaker": speaker, "text": text})

    def finalize(self, ended_reason: str):
        self.end_reason = ended_reason or self.end_reason
        live_json = config.TRANSCRIPTS_DIR / f"{self.tag}.live.json"
        live_txt = config.TRANSCRIPTS_DIR / f"{self.tag}.live.txt"
        live_json.write_text(json.dumps(self.turns, indent=2))
        lines = [f"[{x['t']}] {x['speaker'].upper()}: {x['text']}" for x in self.turns]
        live_txt.write_text("\n".join(lines) + "\n")

        summary = {
            "tag": self.tag,
            "scenario_id": self.scenario.id if self.scenario else None,
            "call_sid": self.call_sid,
            "stream_sid": self.stream_sid,
            "ended_reason": self.end_reason,
            "agent_turns": sum(1 for x in self.turns if x["speaker"] == "agent"),
            "patient_turns": sum(1 for x in self.turns if x["speaker"] == "patient"),
            "duration_seconds": int(time.monotonic() - self.started),
        }
        (config.CALLS_DIR / f"{self.tag}.bridge.json").write_text(json.dumps(summary, indent=2))
        self._raw.close()


def session_update(scenario: Scenario | None, instructions_only: bool = False) -> dict:
    """Build the GA session.update payload (audio nested under session.audio)."""
    instructions = scenario.system_prompt() if scenario else (
        "You are a patient calling a medical front desk. Wait for the receptionist to "
        "greet you before speaking."
    )
    if instructions_only:
        return {"type": "session.update", "session": {"type": "realtime", "instructions": instructions}}
    return {
        "type": "session.update",
        "session": {
            "type": "realtime",
            "output_modalities": ["audio"],
            "audio": {
                "input": {
                    "format": {"type": "audio/pcmu"},
                    "turn_detection": {
                        "type": "server_vad",
                        "threshold": 0.55,
                        "prefix_padding_ms": 300,
                        "silence_duration_ms": 700,
                        "create_response": True,
                        "interrupt_response": True,
                    },
                    "transcription": {"model": "whisper-1"},
                },
                "output": {
                    "format": {"type": "audio/pcmu"},
                    "voice": config.REALTIME_VOICE,
                },
            },
            "instructions": instructions,
            "tools": [END_CALL_TOOL],
            "tool_choice": "auto",
        },
    }


def _openai_connect():
    url = config.REALTIME_URL.format(model=config.REALTIME_MODEL)
    headers = [("Authorization", f"Bearer {config.OPENAI_API_KEY}")]
    return websockets.connect(url, extra_headers=headers, max_size=None)


@app.get("/health")
async def health():
    return JSONResponse({"ok": True, "model": config.REALTIME_MODEL})


@app.websocket("/media-stream")
async def media_stream(twilio_ws: WebSocket):
    await twilio_ws.accept()
    sess = CallSession(scenario=None, tag=f"unassigned__{int(time.time())}")

    async with _openai_connect() as openai_ws:
        await openai_ws.send(json.dumps(session_update(None)))

        # Shared playback state for clean barge-in (mark-based truncation).
        state = {
            "latest_media_ts": 0,
            "response_start_ts": None,
            "last_item_id": None,
            "audio_ms": 0,
            "marks": [],
        }

        async def send_mark():
            if sess.stream_sid:
                await twilio_ws.send_text(json.dumps(
                    {"event": "mark", "streamSid": sess.stream_sid, "mark": {"name": "audio"}}
                ))
                state["marks"].append("audio")

        async def handle_barge_in():
            if state["last_item_id"] and state["response_start_ts"] is not None:
                elapsed = state["latest_media_ts"] - state["response_start_ts"]
                # Clamp to the audio actually sent so we never truncate past what exists.
                audio_end = int(min(elapsed, state["audio_ms"]))
                if audio_end > 0:
                    await openai_ws.send(json.dumps({
                        "type": "conversation.item.truncate",
                        "item_id": state["last_item_id"],
                        "content_index": 0,
                        "audio_end_ms": audio_end,
                    }))
                await twilio_ws.send_text(json.dumps({"event": "clear", "streamSid": sess.stream_sid}))
                state["marks"].clear()
                state["last_item_id"] = None
                state["response_start_ts"] = None

        async def fallback_opener():
            await asyncio.sleep(config.SILENCE_TIMEOUT_SECONDS)
            if not sess.agent_spoke and not sess.end_requested:
                sess.log_raw("system", {"type": "fallback_opener"})
                await openai_ws.send(json.dumps({
                    "type": "response.create",
                    "response": {"instructions": "Say a brief, natural 'Hello? Is anyone there?' to prompt the receptionist."},
                }))

        async def from_twilio():
            try:
                async for message in twilio_ws.iter_text():
                    data = json.loads(message)
                    event = data.get("event")
                    if event == "media":
                        state["latest_media_ts"] = int(data["media"]["timestamp"])
                        await openai_ws.send(json.dumps({
                            "type": "input_audio_buffer.append",
                            "audio": data["media"]["payload"],
                        }))
                    elif event == "start":
                        start = data["start"]
                        sess.stream_sid = start["streamSid"]
                        sess.call_sid = start.get("callSid", "")
                        params = start.get("customParameters", {}) or {}
                        tag = params.get("tag")
                        scenario_id = params.get("scenario_id")
                        if tag:
                            sess.tag = tag
                            _retag(sess, tag)
                        if scenario_id:
                            try:
                                sess.scenario = get_scenario(scenario_id)
                                await openai_ws.send(json.dumps(
                                    session_update(sess.scenario, instructions_only=True)
                                ))
                            except KeyError as exc:
                                sess.log_raw("system", {"type": "error", "error": {"message": str(exc)}})
                        sess.log_raw("twilio", {"type": "start", "event": "start"})
                        asyncio.create_task(fallback_opener())
                    elif event == "mark":
                        if state["marks"]:
                            state["marks"].pop(0)
                    elif event == "stop":
                        sess.log_raw("twilio", {"type": "stop", "event": "stop"})
                        break
            except (WebSocketDisconnect, websockets.ConnectionClosed):
                pass

        async def from_openai():
            async for raw in openai_ws:
                resp = json.loads(raw)
                rtype = resp.get("type")
                sess.log_raw("openai", resp)

                if rtype == "response.output_audio.delta" and resp.get("delta"):
                    await twilio_ws.send_text(json.dumps({
                        "event": "media",
                        "streamSid": sess.stream_sid,
                        "media": {"payload": resp["delta"]},
                    }))
                    if state["response_start_ts"] is None:
                        state["response_start_ts"] = state["latest_media_ts"]
                        state["audio_ms"] = 0
                    if resp.get("item_id"):
                        state["last_item_id"] = resp["item_id"]
                    state["audio_ms"] += len(base64.b64decode(resp["delta"])) / 8.0
                    await send_mark()

                elif rtype == "input_audio_buffer.speech_started":
                    sess.agent_spoke = True
                    await handle_barge_in()

                elif rtype == "conversation.item.input_audio_transcription.completed":
                    sess.agent_spoke = True
                    sess.add_turn("agent", resp.get("transcript", ""))

                elif rtype == "response.output_audio_transcript.done":
                    sess.add_turn("patient", resp.get("transcript", ""))

                elif rtype == "response.function_call_arguments.done":
                    if resp.get("name") == "end_call":
                        try:
                            args = json.loads(resp.get("arguments") or "{}")
                        except json.JSONDecodeError:
                            args = {}
                        sess.end_requested = True
                        sess.end_reason = args.get("reason", "end_call")
                        await openai_ws.send(json.dumps({
                            "type": "conversation.item.create",
                            "item": {
                                "type": "function_call_output",
                                "call_id": resp.get("call_id"),
                                "output": json.dumps({"status": "ending"}),
                            },
                        }))
                        asyncio.create_task(drain_and_hangup())

                elif rtype == "error":
                    sess.log_raw("openai", resp)

        async def drain_and_hangup():
            # Let the goodbye audio finish playing on Twilio, then end the call.
            for _ in range(40):  # up to ~4s
                if not state["marks"]:
                    break
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.5)
            try:
                await twilio_ws.close()
            except RuntimeError:
                pass

        async def max_duration_guard():
            await asyncio.sleep(config.MAX_CALL_SECONDS)
            if not sess.end_requested:
                sess.end_reason = "max_duration"
            try:
                await twilio_ws.close()
            except RuntimeError:
                pass

        guard = asyncio.create_task(max_duration_guard())
        t_twilio = asyncio.create_task(from_twilio())
        t_openai = asyncio.create_task(from_openai())
        try:
            done, _ = await asyncio.wait({t_twilio, t_openai}, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.exception()  # retrieve so expected closures don't warn
        finally:
            guard.cancel()
            for task in (t_twilio, t_openai):
                task.cancel()
            reason = sess.end_reason or "stream_closed"
            sess.finalize(reason)


def _retag(sess: CallSession, new_tag: str):
    """Re-point the raw-event writer once the real call tag arrives in the start event."""
    old = sess.raw_path
    sess._raw.close()
    sess.raw_path = config.RAW_EVENTS_DIR / f"{new_tag}.jsonl"
    if old.exists():
        old.replace(sess.raw_path)
    sess._raw = sess.raw_path.open("a")
