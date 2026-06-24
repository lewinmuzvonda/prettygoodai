import json
from pathlib import Path

from openai import OpenAI

from .. import config

_client = OpenAI(api_key=config.OPENAI_API_KEY)


def _anchor(seconds: float) -> str:
    s = max(0, int(seconds))
    return f"{s // 60:02d}:{s % 60:02d}"


def _transcribe_channel(path: Path, speaker: str) -> list[dict]:
    with path.open("rb") as fh:
        result = _client.audio.transcriptions.create(
            model=config.TRANSCRIBE_MODEL,
            file=fh,
            response_format="verbose_json",
        )
    turns = []
    for seg in getattr(result, "segments", None) or []:
        text = (seg.text or "").strip()
        if text:
            turns.append({"t_seconds": float(seg.start), "speaker": speaker, "text": text})
    return turns


def canonical_transcript(record: dict) -> dict:
    """Build a speaker-labelled, timestamped transcript for one call.

    Prefers the dual-channel recording (separate whisper pass per speaker, merged by
    time); falls back to the bridge's live transcript when no split recording exists.
    """
    recording = record.get("recording") or {}
    patient_wav = recording.get("patient_wav")
    agent_wav = recording.get("agent_wav")

    if patient_wav and agent_wav:
        turns = []
        try:
            turns += _transcribe_channel(Path(patient_wav), "patient")
            turns += _transcribe_channel(Path(agent_wav), "agent")
            turns.sort(key=lambda x: x["t_seconds"])
            out = [{"t": _anchor(x["t_seconds"]), "speaker": x["speaker"], "text": x["text"]} for x in turns]
            return {"turns": out, "source": "recording"}
        except Exception as exc:  # noqa: BLE001
            print(f"    recording transcription failed ({exc}); falling back to live transcript")

    live = config.TRANSCRIPTS_DIR / f"{record['tag']}.live.json"
    if live.exists():
        return {"turns": json.loads(live.read_text()), "source": "live"}
    return {"turns": [], "source": "none"}


def render_transcript(turns: list[dict]) -> str:
    return "\n".join(f"[{t['t']}] {t['speaker'].upper()}: {t['text']}" for t in turns) + "\n"
