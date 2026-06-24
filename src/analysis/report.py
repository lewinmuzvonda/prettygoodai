import json
from pathlib import Path

SEVERITY_ORDER = {"High": 0, "Medium": 1, "Low": 2}


def dedupe(bugs: list[dict]) -> list[dict]:
    seen = set()
    out = []
    for bug in bugs:
        key = (bug.get("call_id"), bug.get("anchor"), (bug.get("title") or "").lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(bug)
    return out


def sort_bugs(bugs: list[dict]) -> list[dict]:
    return sorted(bugs, key=lambda b: (SEVERITY_ORDER.get(b.get("severity"), 3), b.get("call_id", "")))


def render(bugs: list[dict], quality: list[dict]) -> str:
    bugs = sort_bugs(dedupe(bugs))
    counts = {s: sum(1 for b in bugs if b.get("severity") == s) for s in ("High", "Medium", "Low")}

    noun = "issue" if len(bugs) == 1 else "issues"
    lines = ["# Athena Voice Agent — Bug Report", ""]
    lines.append(
        f"**{len(bugs)} {noun}** across {len({b['call_id'] for b in bugs})} flagged call(s) — "
        f"{counts['High']} High · {counts['Medium']} Medium · {counts['Low']} Low."
    )
    lines.append("")
    lines.append("Each issue cites the call and timestamp where it occurs. Items marked "
                 "_needs human review_ were not confidently grounded by the automated judge.")
    lines.append("")

    for bug in bugs:
        flag = "  _(needs human review)_" if bug.get("needs_human_review") else ""
        lines.append(f"## [{bug.get('severity')}] {bug.get('title')}{flag}")
        lines.append("")
        lines.append(
            f"**Bug:** {bug.get('what_happened')} **Severity:** {bug.get('severity')}. "
            f"**Call:** {bug.get('call_id')}.txt at {bug.get('anchor')}. "
            f"**Category:** {bug.get('category')}."
        )
        lines.append("")
        if bug.get("excerpt"):
            lines.append(f"> {bug.get('excerpt')}")
            lines.append("")
        lines.append(f"- **Why it matters:** {bug.get('why_it_matters')}")
        lines.append(f"- **Expected behaviour:** {bug.get('expected_behaviour')}")
        lines.append("")

    if quality:
        lines.append("---")
        lines.append("")
        lines.append("## Per-call quality scores")
        lines.append("")
        lines.append("| Call | Scenario | Coherence | Task success | Naturalness | Notes |")
        lines.append("|------|----------|-----------|--------------|-------------|-------|")
        for q in quality:
            qs = q.get("quality", {})
            lines.append(
                f"| {q.get('call_id')} | {q.get('scenario_id')} | {qs.get('coherence', '–')} | "
                f"{qs.get('task_success', '–')} | {qs.get('naturalness', '–')} | {qs.get('notes', '')} |"
            )
        lines.append("")

    if not bugs:
        lines.append("_No grounded issues were found in this batch._")
        lines.append("")
    return "\n".join(lines)


def write_report(bugs: list[dict], quality: list[dict], dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(render(bugs, quality))
    (dest.parent / "bugs.json").write_text(json.dumps(sort_bugs(dedupe(bugs)), indent=2))
    return dest
