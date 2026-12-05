"""Stream every WAV in a folder through the deployed trader WebSocket and report
latency and field accuracy. No microphone, repeatable, works against Cloud Run.

    python scripts/run_latency.py recordings/mixed/clean
    python scripts/run_latency.py recordings/mixed/10db --url wss://.../ws/trader

Latency here is end of audio to first reply audio byte, measured at the client,
so it includes the network both ways: what the trader actually feels. Each file
is one fresh WebSocket session. Fields are scored against entries.json in the
same folder if present. Prints a markdown table for the deck.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import websockets  # noqa: E402

from fincount.harness.audio import load_pcm, seconds  # noqa: E402
from fincount.harness.scoring import FIELDS, ExpectedEntry, compare_fields, percentile  # noqa: E402

DEFAULT_URL = "wss://fincount-a6ef3f3w3a-el.a.run.app/ws/trader"
CHUNK_BYTES = 16000 * 2 // 10  # 100 ms
TURN_TIMEOUT = 25.0
import random  # noqa: E402

_rng = random.Random(7)
TRAILING_SILENCE = b"".join(
    _rng.randint(-8, 8).to_bytes(2, "little", signed=True) for _ in range(16000 * 3 // 2)
)  # 1.5 s of faint room noise so server-side VAD sees the end of speech without hallucinating on zeros


async def run_one(url: str, pcm: bytes) -> dict:
    result = {"proposed": None, "heard": "", "said": "", "latency_ms": None, "server_latency_ms": None, "error": None}
    first_audio_at = None

    async def drain_early(socket) -> None:
        """Audio can start before we finish sending; catch its timestamp and transcripts."""
        nonlocal first_audio_at
        try:
            while True:
                message = await socket.recv()
                if isinstance(message, bytes):
                    first_audio_at = first_audio_at or time.perf_counter()
                else:
                    note(json.loads(message))
        except Exception:  # noqa: BLE001 - cancelled or closed
            return

    def note(payload: dict) -> None:
        if payload["type"] == "heard":
            text = payload["text"]
            result["heard"] = text if text.startswith(result["heard"]) or text == result["heard"] else result["heard"] + text
        elif payload["type"] == "said":
            text = payload["text"]
            result["said"] = text if text.startswith(result["said"]) or text == result["said"] else result["said"] + text
        elif payload["type"] == "tool_call" and payload["name"] == "propose_sale":
            result["proposed"] = payload["args"]
        elif payload["type"] == "turn_complete" and payload.get("latency_ms") is not None:
            result["server_latency_ms"] = payload["latency_ms"]

    try:
        async with websockets.connect(url, max_size=None) as socket:
            early = asyncio.create_task(drain_early(socket))
            audio = pcm + TRAILING_SILENCE
            for offset in range(0, len(audio), CHUNK_BYTES):
                await socket.send(audio[offset : offset + CHUNK_BYTES])
                await asyncio.sleep(0.1)
            early.cancel()
            await asyncio.gather(early, return_exceptions=True)
            await socket.send(json.dumps({"type": "end"}))
            speech_ended_at = time.perf_counter() - 1.5
            deadline = speech_ended_at + TURN_TIMEOUT
            while time.perf_counter() < deadline:
                message = await asyncio.wait_for(socket.recv(), timeout=deadline - time.perf_counter())
                if isinstance(message, bytes):
                    first_audio_at = first_audio_at or time.perf_counter()
                    continue
                payload = json.loads(message)
                note(payload)
                if first_audio_at is not None:
                    result["latency_ms"] = max(0, round((first_audio_at - speech_ended_at) * 1000))
                if payload["type"] == "turn_complete" and result["proposed"] is not None and first_audio_at is not None:
                    result["latency_ms"] = max(0, round((first_audio_at - speech_ended_at) * 1000))
                    break
    except (TimeoutError, asyncio.TimeoutError):
        result["error"] = "timeout"
    except Exception as error:  # noqa: BLE001
        result["error"] = f"{type(error).__name__}: {error}"[:120]
    return result


async def main(folder: Path, url: str) -> None:
    clips = sorted(folder.glob("*.wav"))
    if not clips:
        sys.exit(f"no WAV files in {folder}")
    manifest = folder / "entries.json"
    expected = {}
    if manifest.exists():
        expected = {e.file: e for e in (ExpectedEntry(**item) for item in json.loads(manifest.read_text()))}
    rows, latencies, field_hits = [], [], {field: 0 for field in FIELDS}
    print(f"{folder.name}: {len(clips)} clips -> {url}\n")
    for clip in clips:
        pcm = load_pcm(clip)
        outcome = await run_one(url, pcm)
        if outcome["latency_ms"] is not None:
            latencies.append(outcome["latency_ms"])
        score = compare_fields(expected[clip.name], outcome["proposed"]) if clip.name in expected else {}
        for field, ok in score.items():
            field_hits[field] += int(ok)
        misses = [field for field, ok in score.items() if not ok]
        status = outcome["error"] or ("ok" if not misses else "missed " + ", ".join(misses))
        print(f"  {clip.name:<32} {seconds(pcm):4.1f}s  latency {outcome['latency_ms'] or '-':>5}  {status}")
        if misses or outcome["error"] or not score:
            print(f"      heard: {outcome['heard'].strip()!r}\n      said:  {outcome['said'].strip()!r}\n      got:   {outcome['proposed']}")
        rows.append((clip.name, outcome, score))
    scored = sum(1 for _, _, score in rows if score)
    print(f"\n| condition | clips | p50 ms | p95 ms | " + " | ".join(f.replace('_per_kilogram', '') for f in FIELDS) + " | all 5 |")
    print("|---|---|---|---|" + "---|" * (len(FIELDS) + 1))
    accuracy = [f"{100 * field_hits[f] / scored:.0f}%" if scored else "-" for f in FIELDS]
    all_five = sum(1 for _, _, score in rows if score and all(score.values()))
    print(f"| {folder.name} | {len(clips)} | {percentile(latencies, 0.5) or '-'} | {percentile(latencies, 0.95) or '-'} | "
          + " | ".join(accuracy) + f" | {f'{100 * all_five / scored:.0f}%' if scored else '-'} |")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--url", default=DEFAULT_URL)
    args = parser.parse_args()
    asyncio.run(main(args.folder, args.url))
