"""Pretend to be Twilio: stream a WAV or MP3 file to the server as live call audio.

Use this to test everything except the phone network:

    python tools/simulate_call.py my_clip.wav
    python tools/simulate_call.py my_clip.wav --speed 5     # 5x faster than real time
    python tools/simulate_call.py my_clip.wav --speed 0     # as fast as possible

Then open http://localhost:8000 to watch the dashboard.
The messages match Twilio Media Streams: connected, start, media (base64 mu-law, 8 kHz, 20 ms), stop.
"""

import argparse
import asyncio
import base64
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.audio import load_audio_8k, mulaw_encode  # noqa: E402

FRAME = 160  # samples per 20 ms at 8 kHz


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("wav")
    p.add_argument("--url", default="ws://localhost:8000/media")
    p.add_argument("--caller", default="+910000000000")
    p.add_argument("--speed", type=float, default=1.0, help="1 = real time, 0 = no waiting")
    args = p.parse_args()

    import websockets

    pcm = load_audio_8k(args.wav)
    pcm = pcm[: len(pcm) - len(pcm) % FRAME]
    print(f"Streaming {len(pcm) / 8000:.1f} s of audio to {args.url}")

    async with websockets.connect(args.url) as ws:
        await ws.send(json.dumps({"event": "connected", "protocol": "Call", "version": "1.0.0"}))
        await ws.send(json.dumps({
            "event": "start", "streamSid": "MZsim",
            "start": {"streamSid": "MZsim", "callSid": "CAsim", "customParameters": {"caller": args.caller},
                      "mediaFormat": {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}},
        }))
        for i in range(0, len(pcm), FRAME):
            payload = base64.b64encode(mulaw_encode(pcm[i:i + FRAME])).decode()
            await ws.send(json.dumps({"event": "media", "streamSid": "MZsim",
                                      "media": {"track": "inbound", "chunk": str(i // FRAME), "payload": payload}}))
            if args.speed > 0:
                await asyncio.sleep(0.02 / args.speed)
        await ws.send(json.dumps({"event": "stop", "streamSid": "MZsim"}))
        await asyncio.sleep(0.5)
    dashboard = args.url.replace("wss://", "https://").replace("ws://", "http://").removesuffix("/media")
    print(f"Done. Check the dashboard at {dashboard}")


if __name__ == "__main__":
    asyncio.run(main())
