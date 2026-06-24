import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

ARTIFACTS = ROOT / "artifacts"
RECORDINGS_DIR = ARTIFACTS / "recordings"
TRANSCRIPTS_DIR = ARTIFACTS / "transcripts"
RAW_EVENTS_DIR = ARTIFACTS / "raw_events"
CALLS_DIR = ARTIFACTS / "calls"
for _d in (RECORDINGS_DIR, TRANSCRIPTS_DIR, RAW_EVENTS_DIR, CALLS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.getenv("TWILIO_FROM_NUMBER", "")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
REALTIME_MODEL = os.getenv("REALTIME_MODEL", "gpt-realtime-2")
REALTIME_VOICE = os.getenv("REALTIME_VOICE", "marin")
JUDGE_MODEL = os.getenv("JUDGE_MODEL", "gpt-4.1")
TRANSCRIBE_MODEL = os.getenv("TRANSCRIBE_MODEL", "whisper-1")

PUBLIC_WS_URL = os.getenv("PUBLIC_WS_URL", "")
ASSESSMENT_NUMBER = os.getenv("ASSESSMENT_NUMBER", "+18054398008")
BRIDGE_PORT = int(os.getenv("BRIDGE_PORT", "5050"))
MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "240"))
SILENCE_TIMEOUT_SECONDS = int(os.getenv("SILENCE_TIMEOUT_SECONDS", "20"))

REALTIME_URL = "wss://api.openai.com/v1/realtime?model={model}"


class DestinationNotAllowed(Exception):
    pass


def assert_dialable(number: str) -> str:
    """Only the configured assessment line may ever be dialled (FR-C2, NFR-5)."""
    normalized = number.strip().replace(" ", "").replace("-", "")
    if normalized != ASSESSMENT_NUMBER:
        raise DestinationNotAllowed(
            f"Refusing to dial {number!r}. The only allowed destination is the "
            f"assessment line {ASSESSMENT_NUMBER}."
        )
    return normalized
