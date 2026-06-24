#!/usr/bin/env python3
"""Patient-simulator voice bot — CLI entry point.

Commands:
  python run.py preflight                 check env, allowlist, OpenAI Realtime, Twilio
  python run.py serve                     run the Twilio<->Realtime bridge (uvicorn)
  python run.py call --scenarios all      place outbound calls (all | mvp | id,id,...)
  python run.py analyze                   transcribe + judge completed calls -> bug report
  python run.py list                      list available scenarios

Typical run (after setup):  ngrok http 5050  →  python run.py call --scenarios mvp --with-server
"""
import argparse
import asyncio
import json
import sys
import threading
import time

from src import config
from src.analysis import judge as judge_mod
from src.analysis import report as report_mod
from src.analysis import transcribe as transcribe_mod
from src.persona import get_scenario, load_scenarios


def cmd_list(_args):
    for sid, s in load_scenarios().items():
        print(f"  {sid:32s} [{s.family}]  {s.objective}")


def cmd_preflight(_args):
    ok = True
    print("Environment")
    for key in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "OPENAI_API_KEY"):
        val = getattr(config, key)
        mark = "✓" if val else "✗"
        print(f"  {mark} {key:20s} {'set' if val else 'MISSING'}")
        ok = ok and bool(val)
    print(f"  • assessment number : {config.ASSESSMENT_NUMBER}")
    print(f"  • caller (from)     : {config.TWILIO_FROM_NUMBER}")
    print(f"  • public ws url     : {config.PUBLIC_WS_URL}")
    print(f"  • realtime model    : {config.REALTIME_MODEL}  (voice {config.REALTIME_VOICE})")

    print("\nAllowlist")
    try:
        config.assert_dialable(config.ASSESSMENT_NUMBER)
        print("  ✓ assessment number is dialable")
    except config.DestinationNotAllowed as exc:
        print(f"  ✗ {exc}"); ok = False
    try:
        config.assert_dialable("+15555550123")
        print("  ✗ allowlist failed to block a non-assessment number"); ok = False
    except config.DestinationNotAllowed:
        print("  ✓ non-assessment numbers are refused")

    print("\nTwilio")
    try:
        from twilio.rest import Client
        acct = Client(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN).api.accounts(
            config.TWILIO_ACCOUNT_SID).fetch()
        print(f"  ✓ account reachable: {acct.friendly_name} ({acct.status})")
    except Exception as exc:  # noqa: BLE001
        print(f"  ✗ Twilio check failed: {exc}"); ok = False

    print("\nOpenAI Realtime handshake")
    model = asyncio.run(_realtime_handshake())
    if model:
        print(f"  ✓ realtime session established with {model}")
        if model != config.REALTIME_MODEL:
            print(f"    note: set REALTIME_MODEL={model} in .env")
    else:
        print("  ✗ could not establish a realtime session with any candidate model"); ok = False

    print("\nPREFLIGHT:", "PASS" if ok else "ISSUES FOUND")
    return 0 if ok else 1


async def _realtime_handshake():
    import websockets
    from src.bridge import session_update

    candidates = [config.REALTIME_MODEL]
    for fb in ("gpt-realtime", "gpt-realtime-2"):
        if fb not in candidates:
            candidates.append(fb)
    headers = [("Authorization", f"Bearer {config.OPENAI_API_KEY}")]
    for model in candidates:
        url = config.REALTIME_URL.format(model=model)
        try:
            async with websockets.connect(url, extra_headers=headers, max_size=None) as ws:
                await ws.send(json.dumps(session_update(None)))
                for _ in range(10):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if msg.get("type") in ("session.created", "session.updated"):
                        return model
                    if msg.get("type") == "error":
                        break
        except Exception as exc:  # noqa: BLE001
            print(f"    {model}: {exc}")
    return None


def _start_bridge_thread():
    import uvicorn
    from src.bridge import app

    cfg = uvicorn.Config(app, host="0.0.0.0", port=config.BRIDGE_PORT, log_level="warning")
    server = uvicorn.Server(cfg)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)
    print(f"  bridge server running on :{config.BRIDGE_PORT}")
    return server


def cmd_serve(_args):
    import uvicorn
    print(f"Bridge listening on :{config.BRIDGE_PORT}  (expose via: ngrok http {config.BRIDGE_PORT})")
    uvicorn.run("src.bridge:app", host="0.0.0.0", port=config.BRIDGE_PORT, log_level="info")


def cmd_call(args):
    from src import orchestrator

    if "REPLACE-WITH-NGROK" in config.PUBLIC_WS_URL or not config.PUBLIC_WS_URL.startswith("wss://"):
        print("✗ PUBLIC_WS_URL is not set to your ngrok wss URL. Edit .env first.")
        return 1

    scenario_ids = orchestrator.resolve_scenarios(args.scenarios)
    print(f"Running {len(scenario_ids)} scenario(s): {', '.join(scenario_ids)}\n")

    server = _start_bridge_thread() if args.with_server else None
    try:
        results = orchestrator.run_batch(scenario_ids)
    finally:
        if server:
            server.should_exit = True

    done = sum(1 for r in results if r.get("status") == "completed")
    print(f"\nDone. {done}/{len(results)} calls completed.")
    if args.analyze:
        _analyze()
    return 0


def cmd_analyze(_args):
    _analyze()
    return 0


def _analyze():
    records = []
    for path in sorted(config.CALLS_DIR.glob("*.call.json")):
        records.append(json.loads(path.read_text()))
    records = [r for r in records if r.get("status") == "completed" or r.get("recording")]
    if not records:
        print("No completed call records found. Nothing to analyze.")
        return

    records.sort(key=lambda r: r.get("created_at", ""))
    all_bugs, quality, index = [], [], []

    for i, record in enumerate(records, 1):
        call_id = f"transcript-{i:02d}"
        scenario = get_scenario(record["scenario_id"])
        print(f"[{i}/{len(records)}] {call_id}  ({record['scenario_id']})")

        canon = transcribe_mod.canonical_transcript(record)
        text = transcribe_mod.render_transcript(canon["turns"])
        (config.TRANSCRIPTS_DIR / f"{call_id}.txt").write_text(text)
        (config.TRANSCRIPTS_DIR / f"{call_id}.json").write_text(json.dumps(canon["turns"], indent=2))
        index.append({"call_id": call_id, "tag": record["tag"], "scenario_id": record["scenario_id"],
                      "transcript_source": canon["source"]})

        if not canon["turns"]:
            print("    empty transcript — skipping judge")
            continue
        verdict = judge_mod.judge_call(call_id, scenario, text)
        all_bugs.extend(verdict["bugs"])
        quality.append({"call_id": call_id, "scenario_id": scenario.id, "quality": verdict.get("quality", {})})
        print(f"    {len(verdict['bugs'])} issue(s)")

    (config.TRANSCRIPTS_DIR / "index.json").write_text(json.dumps(index, indent=2))
    dest = config.ROOT / "docs" / "bug_report.md"
    report_mod.write_report(all_bugs, quality, dest)
    print(f"\nBug report written to {dest}  ({len(all_bugs)} issues across {len(quality)} calls)")


def main():
    parser = argparse.ArgumentParser(description="Patient-simulator voice bot")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("preflight")
    sub.add_parser("serve")
    sub.add_parser("list")
    sub.add_parser("analyze")

    p_call = sub.add_parser("call")
    p_call.add_argument("--scenarios", default="mvp", help="all | mvp | comma,separated,ids")
    p_call.add_argument("--with-server", action="store_true", help="run the bridge in-process")
    p_call.add_argument("--analyze", action="store_true", help="analyze right after the batch")

    # Allow `python run.py --scenarios all` as shorthand for the call command.
    argv = sys.argv[1:]
    if argv and argv[0] not in {"preflight", "serve", "list", "analyze", "call", "-h", "--help"}:
        argv = ["call"] + argv

    args = parser.parse_args(argv)
    dispatch = {
        "preflight": cmd_preflight, "serve": cmd_serve, "list": cmd_list,
        "call": cmd_call, "analyze": cmd_analyze,
    }
    if not args.command:
        parser.print_help(); return 0
    return dispatch[args.command](args) or 0


if __name__ == "__main__":
    raise SystemExit(main())
