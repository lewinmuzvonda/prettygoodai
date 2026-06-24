"""Control API for the patient-simulator UI.

A thin FastAPI layer over the existing orchestrator + analysis pipeline. It lists
scenarios and completed calls, serves recordings and transcripts, exposes the bug
report, and kicks off call/analyze runs as background jobs. The Angular UI talks
only to this service.
"""
import json
import threading
import time
import urllib.request
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import config, orchestrator
from .analysis import pipeline
from .persona import load_scenarios

app = FastAPI(title="Patient Simulator Control API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, dict] = {}


def _bridge_reachable() -> bool:
    if not config.PUBLIC_WS_URL.startswith("wss://"):
        return False
    health = config.PUBLIC_WS_URL.replace("wss://", "https://").replace("/media-stream", "/health")
    try:
        with urllib.request.urlopen(health, timeout=4) as resp:
            return resp.status == 200
    except Exception:  # noqa: BLE001
        return False


def _index_map() -> dict[str, str]:
    path = config.TRANSCRIPTS_DIR / "index.json"
    if not path.exists():
        return {}
    return {x["tag"]: x["call_id"] for x in json.loads(path.read_text())}


def _bridge_summary(tag: str) -> dict:
    path = config.CALLS_DIR / f"{tag}.bridge.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _run_calls_job(job_id: str, scenario_ids: list[str]):
    job = JOBS[job_id]
    job["status"] = "running"
    try:
        for i, sid in enumerate(scenario_ids, 1):
            job["log"].append(f"[{i}/{len(scenario_ids)}] {sid}: placing call…")
            try:
                rec = orchestrator.run_scenario(sid)
                job["results"].append({"scenario_id": sid, "status": rec.get("status"), "tag": rec.get("tag")})
                job["log"].append(f"    {sid}: {rec.get('status')}")
            except Exception as exc:  # noqa: BLE001
                job["results"].append({"scenario_id": sid, "status": "error", "error": str(exc)})
                job["log"].append(f"    {sid}: ERROR {exc}")
            if i < len(scenario_ids):
                time.sleep(6)
        job["status"] = "done"
        job["log"].append("Batch complete.")
    except Exception as exc:  # noqa: BLE001
        job["status"] = "error"
        job["log"].append(f"Job failed: {exc}")


def _analyze_job(job_id: str):
    job = JOBS[job_id]
    job["status"] = "running"
    try:
        summary = pipeline.analyze_all(progress=lambda m: job["log"].append(m))
        job["results"] = [summary]
        job["status"] = "done"
    except Exception as exc:  # noqa: BLE001
        job["status"] = "error"
        job["log"].append(f"Analyze failed: {exc}")


def _start_job(kind: str, target, *args) -> str:
    job_id = uuid.uuid4().hex[:8]
    JOBS[job_id] = {"id": job_id, "kind": kind, "status": "queued", "log": [], "results": []}
    threading.Thread(target=target, args=(job_id, *args), daemon=True).start()
    return job_id


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/state")
def state():
    return {
        "model": config.REALTIME_MODEL,
        "voice": config.REALTIME_VOICE,
        "judge_model": config.JUDGE_MODEL,
        "caller_number": config.TWILIO_FROM_NUMBER,
        "assessment_number": config.ASSESSMENT_NUMBER,
        "public_ws_url": config.PUBLIC_WS_URL,
        "bridge_reachable": _bridge_reachable(),
        "counts": {
            "calls": len(list(config.CALLS_DIR.glob("*.bridge.json"))),
            "recordings_mp3": len(list(config.RECORDINGS_DIR.glob("*.mp3"))),
            "transcripts": len(list(config.TRANSCRIPTS_DIR.glob("transcript-*.txt"))),
        },
    }


@app.get("/api/scenarios")
def scenarios():
    return [
        {"id": s.id, "family": s.family, "persona": s.persona, "objective": s.objective}
        for s in load_scenarios().values()
    ]


@app.get("/api/calls")
def calls():
    index = _index_map()
    out = []
    for path in config.CALLS_DIR.glob("*.call.json"):
        rec = json.loads(path.read_text())
        tag = rec["tag"]
        bridge = _bridge_summary(tag)
        recording = rec.get("recording") or {}
        mp3 = Path(recording["mp3"]).name if recording.get("mp3") else None
        ogg = Path(recording["ogg"]).name if recording.get("ogg") else None
        out.append({
            "tag": tag,
            "scenario_id": rec.get("scenario_id"),
            "call_id": index.get(tag),
            "status": rec.get("status"),
            "created_at": rec.get("created_at"),
            "duration_seconds": bridge.get("duration_seconds"),
            "agent_turns": bridge.get("agent_turns"),
            "patient_turns": bridge.get("patient_turns"),
            "ended_reason": bridge.get("ended_reason"),
            "mp3": mp3,
            "ogg": ogg,
        })
    out.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return out


@app.get("/api/calls/{tag}/transcript")
def transcript(tag: str):
    index = _index_map()
    call_id = index.get(tag)
    if call_id:
        canonical = config.TRANSCRIPTS_DIR / f"{call_id}.json"
        if canonical.exists():
            return {"tag": tag, "source": "recording", "turns": json.loads(canonical.read_text())}
    live = config.TRANSCRIPTS_DIR / f"{tag}.live.json"
    if live.exists():
        return {"tag": tag, "source": "live", "turns": json.loads(live.read_text())}
    raise HTTPException(404, "No transcript for this call yet — run analyze.")


@app.get("/api/recordings/{name}")
def recording(name: str):
    if "/" in name or ".." in name or not name.endswith((".mp3", ".ogg", ".wav")):
        raise HTTPException(400, "bad filename")
    path = config.RECORDINGS_DIR / name
    if not path.exists():
        raise HTTPException(404, "recording not found")
    media = {"mp3": "audio/mpeg", "ogg": "audio/ogg", "wav": "audio/wav"}[name.rsplit(".", 1)[1]]
    return FileResponse(path, media_type=media)


@app.get("/api/report")
def report():
    bugs_path = config.ROOT / "docs" / "bugs.json"
    md_path = config.ROOT / "docs" / "bug_report.md"
    bugs = json.loads(bugs_path.read_text()) if bugs_path.exists() else []
    summary = {s: sum(1 for b in bugs if b.get("severity") == s) for s in ("High", "Medium", "Low")}
    return {
        "markdown": md_path.read_text() if md_path.exists() else "",
        "bugs": bugs,
        "summary": {**summary, "total": len(bugs)},
    }


@app.post("/api/run")
def run(payload: dict):
    selector = (payload or {}).get("scenarios", "mvp")
    if not _bridge_reachable():
        raise HTTPException(409, "Bridge/tunnel not reachable. Start the bridge and set PUBLIC_WS_URL.")
    try:
        scenario_ids = orchestrator.resolve_scenarios(selector)
    except KeyError as exc:
        raise HTTPException(400, str(exc))
    return {"job_id": _start_job("calls", _run_calls_job, scenario_ids), "scenarios": scenario_ids}


@app.post("/api/analyze")
def analyze():
    return {"job_id": _start_job("analyze", _analyze_job)}


@app.get("/api/jobs/{job_id}")
def job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, "unknown job")
    return JOBS[job_id]
