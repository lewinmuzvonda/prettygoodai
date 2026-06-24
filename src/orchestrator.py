import json
import subprocess
import time
from pathlib import Path

from . import config, twilio_client
from .persona import load_scenarios

MVP_SCENARIOS = [
    "new_patient_cooperative",
    "named_provider_specific_time",
    "reschedule_existing",
    "cancel_appointment",
    "refill_standard",
    "refill_controlled_substance",
    "hours_sunday_probe",
    "location_parking",
    "insurance_plan_probe",
    "ambiguous_symptom",
]


def _tag(scenario_id: str) -> str:
    return f"{scenario_id}__{time.strftime('%Y%m%d-%H%M%S')}"


def _have_ffmpeg() -> bool:
    return subprocess.run(["which", "ffmpeg"], capture_output=True).returncode == 0


def transcode(wav: Path, tag: str) -> dict:
    """Produce the mp3/ogg deliverables and split dual-channel into per-speaker mono files."""
    out = {"wav": str(wav)}
    if not _have_ffmpeg():
        return out
    base = config.RECORDINGS_DIR / tag
    mp3 = base.with_suffix(".mp3")
    ogg = base.with_suffix(".ogg")
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), str(mp3)], capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), "-c:a", "libopus", str(ogg)], capture_output=True)
    # Dual-channel outbound recording: channel 0 = Athena (callee), channel 1 = our patient bot.
    ch_agent = base.parent / f"{tag}.agent.wav"
    ch_patient = base.parent / f"{tag}.patient.wav"
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), "-af", "pan=mono|c0=c0", str(ch_agent)], capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-i", str(wav), "-af", "pan=mono|c0=c1", str(ch_patient)], capture_output=True)
    out.update({"mp3": str(mp3), "ogg": str(ogg)})
    if ch_patient.exists():
        out["patient_wav"] = str(ch_patient)
    if ch_agent.exists():
        out["agent_wav"] = str(ch_agent)
    return out


def run_scenario(scenario_id: str) -> dict:
    scenarios = load_scenarios()
    if scenario_id not in scenarios:
        raise KeyError(f"Unknown scenario {scenario_id!r}")
    tag = _tag(scenario_id)
    record = {"tag": tag, "scenario_id": scenario_id, "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}

    print(f"  → placing call for {scenario_id} (tag {tag})")
    call_sid = twilio_client.place_call(tag, scenario_id)
    record["call_sid"] = call_sid
    print(f"    call SID {call_sid}; waiting for completion…")

    status = twilio_client.wait_for_completion(call_sid)
    record["status"] = status
    print(f"    call {status}")

    if status == "completed":
        wav = config.RECORDINGS_DIR / f"{tag}.wav"
        path = twilio_client.fetch_recording_wav(call_sid, wav)
        if path:
            record["recording"] = transcode(path, tag)
            print(f"    recording saved + transcoded")
        else:
            print("    no recording available")

    (config.CALLS_DIR / f"{tag}.call.json").write_text(json.dumps(record, indent=2))
    return record


def run_batch(scenario_ids: list[str], gap_seconds: int = 8) -> list[dict]:
    results = []
    for i, sid in enumerate(scenario_ids, 1):
        print(f"[{i}/{len(scenario_ids)}] {sid}")
        try:
            results.append(run_scenario(sid))
        except Exception as exc:  # noqa: BLE001
            print(f"    ! failed: {exc}")
            results.append({"scenario_id": sid, "status": "error", "error": str(exc)})
        if i < len(scenario_ids):
            time.sleep(gap_seconds)  # be gentle on the test line (NFR-5)
    return results


def resolve_scenarios(selector: str) -> list[str]:
    scenarios = load_scenarios()
    if selector == "all":
        return list(scenarios.keys())
    if selector == "mvp":
        return MVP_SCENARIOS
    ids = [s.strip() for s in selector.split(",") if s.strip()]
    unknown = [s for s in ids if s not in scenarios]
    if unknown:
        raise KeyError(f"Unknown scenario(s): {', '.join(unknown)}")
    return ids
