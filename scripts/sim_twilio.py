"""Local Twilio Media-Stream simulator — drives the bridge against the real OpenAI
Realtime API without placing a phone call. Streams μ-law silence; after the silence
timeout the persona's fallback opener should fire, proving audio flows back and the
transcript accumulates. Run the bridge first (python run.py serve)."""
import asyncio
import base64
import json
import sys

import websockets

PORT = sys.argv[1] if len(sys.argv) > 1 else "5050"
SCENARIO = sys.argv[2] if len(sys.argv) > 2 else "hours_sunday_probe"
SILENCE = base64.b64encode(b"\xff" * 160).decode()  # 20ms of μ-law silence


async def main():
    uri = f"ws://localhost:{PORT}/media-stream"
    async with websockets.connect(uri) as ws:
        await ws.send(json.dumps({"event": "connected", "protocol": "Call", "version": "1.0"}))
        await ws.send(json.dumps({
            "event": "start",
            "start": {
                "streamSid": "MZsimulated0001",
                "callSid": "CAsimulated0001",
                "customParameters": {"tag": "SIMTEST__local", "scenario_id": SCENARIO},
            },
        }))

        received = {"media": 0, "mark": 0, "clear": 0}

        async def pump_silence():
            ts = 0
            for _ in range(1400):  # ~28s of 20ms frames
                ts += 20
                await ws.send(json.dumps({
                    "event": "media",
                    "streamSid": "MZsimulated0001",
                    "media": {"timestamp": ts, "payload": SILENCE},
                }))
                # echo any pending marks back like Twilio does
                await asyncio.sleep(0.02)

        async def reader():
            try:
                async for msg in ws:
                    data = json.loads(msg)
                    ev = data.get("event")
                    if ev in received:
                        received[ev] += 1
                        if ev == "mark":
                            await ws.send(json.dumps({
                                "event": "mark", "streamSid": "MZsimulated0001",
                                "mark": {"name": data.get("mark", {}).get("name", "audio")},
                            }))
            except websockets.ConnectionClosed:
                pass

        pump = asyncio.create_task(pump_silence())
        read = asyncio.create_task(reader())
        await asyncio.wait({pump}, timeout=30)
        pump.cancel()
        read.cancel()
        print("received from bridge:", received)
        print("PASS" if received["media"] > 0 else "FAIL: no audio came back from the persona")


asyncio.run(main())
