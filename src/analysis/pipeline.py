import json

from .. import config
from ..persona import get_scenario
from . import judge as judge_mod
from . import report as report_mod
from . import transcribe as transcribe_mod


def _collect_records() -> list[dict]:
    records = [json.loads(p.read_text()) for p in sorted(config.CALLS_DIR.glob("*.call.json"))]
    records = [r for r in records if r.get("status") == "completed" or r.get("recording")]
    records.sort(key=lambda r: r.get("created_at", ""))
    return records


def analyze_all(progress=None) -> dict:
    """Transcribe + judge every completed call and (re)write docs/bug_report.md.

    `progress` is an optional callable(str) used to stream status lines to a CLI or UI.
    """
    log = progress or (lambda _m: None)
    records = _collect_records()
    if not records:
        log("No completed call records found. Nothing to analyze.")
        return {"calls": 0, "issues": 0, "report": None}

    all_bugs, quality, index = [], [], []
    for i, record in enumerate(records, 1):
        call_id = f"transcript-{i:02d}"
        scenario = get_scenario(record["scenario_id"])
        log(f"[{i}/{len(records)}] {call_id} ({record['scenario_id']})")

        canon = transcribe_mod.canonical_transcript(record)
        text = transcribe_mod.render_transcript(canon["turns"])
        (config.TRANSCRIPTS_DIR / f"{call_id}.txt").write_text(text)
        (config.TRANSCRIPTS_DIR / f"{call_id}.json").write_text(json.dumps(canon["turns"], indent=2))
        index.append({"call_id": call_id, "tag": record["tag"], "scenario_id": record["scenario_id"],
                      "transcript_source": canon["source"]})

        if not canon["turns"]:
            log("    empty transcript — skipping judge")
            continue
        verdict = judge_mod.judge_call(call_id, scenario, text)
        all_bugs.extend(verdict["bugs"])
        quality.append({"call_id": call_id, "scenario_id": scenario.id, "quality": verdict.get("quality", {})})
        log(f"    {len(verdict['bugs'])} issue(s)")

    (config.TRANSCRIPTS_DIR / "index.json").write_text(json.dumps(index, indent=2))
    dest = config.ROOT / "docs" / "bug_report.md"
    report_mod.write_report(all_bugs, quality, dest)
    log(f"Bug report written to {dest} ({len(all_bugs)} issues across {len(quality)} calls)")
    return {"calls": len(quality), "issues": len(all_bugs), "report": str(dest)}
