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


async def run_one(url: str, pcm: bytes) -> dict:
    result = {"proposed": None, "heard": "", "latency_ms": None, "server_latency_ms": None, "error": None}
    try:
        async with websockets.connect(url, max_size=None) as socket:
            for offset in range(0, len(pcm), CHUNK_BYTES):
                await socket.send(pcm[offset : offset + CHUNK_BYTES])
                await asyncio.sleep(0.1)
            await socket.send(json.dumps({"type": "end"}))
            sent_at = time.perf_counter()
            deadline = sent_at + TURN_TIMEOUT
            while time.perf_counter() < deadline:
                message = await asyncio.wait_for(socket.recv(), timeout=deadline - time.perf_counter())
                if isinstance(message, bytes):
                    if result["latency_ms"] is None:
                        result["latency_ms"] = round((time.perf_counter() - sent_at) * 1000)
                    continue
                payload = json.loads(message)
                if payload["type"] == "heard":
                    result["heard"] += payload["text"]
                elif payload["type"] == "tool_call" and payload["name"] == "propose_sale":
                    result["proposed"] = payload["args"]
                elif payload["type"] == "turn_complete":
                    if payload.get("latency_ms") is not None:
                        result["server_latency_ms"] = payload["latency_ms"]
                    if result["proposed"] is not None and result["latency_ms"] is not None:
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
        if misses or outcome["error"]:
            print(f"      heard: {outcome['heard'].strip()!r}\n      got:   {outcome['proposed']}")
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
