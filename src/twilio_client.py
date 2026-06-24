import base64
import time
import urllib.request
from pathlib import Path
from xml.sax.saxutils import quoteattr

from twilio.rest import Client

from . import config

_TERMINAL = {"completed", "failed", "busy", "no-answer", "canceled"}


def _client() -> Client:
    return Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN)


def build_twiml(tag: str, scenario_id: str) -> str:
    return (
        "<Response>"
        "<Connect>"
        f"<Stream url={quoteattr(config.PUBLIC_WS_URL)}>"
        f"<Parameter name=\"tag\" value={quoteattr(tag)}/>"
        f"<Parameter name=\"scenario_id\" value={quoteattr(scenario_id)}/>"
        "</Stream>"
        "</Connect>"
        "</Response>"
    )


def place_call(tag: str, scenario_id: str) -> str:
    """Place the outbound call to the (allowlisted) assessment line. Returns the call SID."""
    to = config.assert_dialable(config.ASSESSMENT_NUMBER)
    call = _client().calls.create(
        to=to,
        from_=config.TWILIO_FROM_NUMBER,
        twiml=build_twiml(tag, scenario_id),
        record=True,
        recording_channels="dual",
        recording_track="both",
        time_limit=config.MAX_CALL_SECONDS,
    )
    return call.sid


def wait_for_completion(call_sid: str, poll: float = 3.0, timeout: int = 360) -> str:
    client = _client()
    deadline = time.time() + timeout
    status = "queued"
    while time.time() < deadline:
        status = client.calls(call_sid).fetch().status
        if status in _TERMINAL:
            return status
        time.sleep(poll)
    return status


def fetch_recording_wav(call_sid: str, dest: Path, wait: int = 60) -> Path | None:
    """Download the dual-channel recording for a call as WAV. Returns the path or None."""
    client = _client()
    deadline = time.time() + wait
    recording = None
    while time.time() < deadline:
        recordings = client.recordings.list(call_sid=call_sid, limit=1)
        if recordings and recordings[0].status == "completed":
            recording = recordings[0]
            break
        time.sleep(3)
    if recording is None:
        return None

    url = (
        f"https://api.twilio.com/2010-04-01/Accounts/{config.TWILIO_ACCOUNT_SID}"
        f"/Recordings/{recording.sid}.wav"
    )
    token = base64.b64encode(
        f"{config.TWILIO_ACCOUNT_SID}:{config.TWILIO_AUTH_TOKEN}".encode()
    ).decode()
    req = urllib.request.Request(url, headers={"Authorization": f"Basic {token}"})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req) as resp, dest.open("wb") as fh:
        fh.write(resp.read())
    return dest
