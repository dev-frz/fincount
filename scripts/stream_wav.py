"""Stream one recorded entry into the live agent and print what happened.

Usage:
    python scripts/stream_wav.py recordings/selvi_sankara.wav
    python scripts/stream_wav.py recordings/selvi_sankara.wav --then-say sari
    python scripts/stream_wav.py recordings/selvi_sankara.wav --save-reply reply.wav

The WAV must be 16 kHz, mono, 16-bit PCM. Convert anything else first:
    ffmpeg -i input.m4a -ac 1 -ar 16000 -sample_fmt s16 recordings/selvi_sankara.wav

Prints the input transcription, every tool call with its result, the output
transcription, and two latencies: end of audio to first reply audio, and end of
audio to turn complete. Nothing here touches the business rules.
"""

import argparse
import asyncio
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from google.adk.agents.live_request_queue import LiveRequestQueue  # noqa: E402
from google.adk.events import Event  # noqa: E402
from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from fincount.agent.agent import (  # noqa: E402
    INPUT_AUDIO_MIME_TYPE,
    INPUT_SAMPLE_RATE,
    OUTPUT_SAMPLE_RATE,
    build_agent,
    build_run_config,
)
from fincount.agent.read_back_observer import ReadBackObserver  # noqa: E402
from fincount.domain.models import Buyer, StockItem  # noqa: E402
from fincount.domain.store import InMemoryStore  # noqa: E402
from fincount.tools.sales_tools import SalesTools  # noqa: E402

CHUNK_MILLISECONDS = 100
IDLE_TIMEOUT_SECONDS = 12.0


def seeded_store() -> InMemoryStore:
    store = InMemoryStore()
    store.save_buyer(Buyer(name="Selvi", credit_limit=5000, outstanding_dues=1000))
    store.save_buyer(Buyer(name="Kumar", credit_limit=2000, outstanding_dues=1900))
    store.save_stock_item(StockItem(fish_name="sankara", kilograms_available=100, opening_kilograms=100, base_rate=350, aliases=["sangara", "shankara", "sankra", "red snapper"]))
    store.save_stock_item(StockItem(fish_name="vanjaram", kilograms_available=40, opening_kilograms=40, base_rate=600, aliases=["seer fish", "vanjiram", "vanjram", "vancharam"]))
    store.save_stock_item(StockItem(fish_name="vaaval", kilograms_available=25, opening_kilograms=25, base_rate=400, aliases=["pomfret", "vavval", "voval", "vowal", "vaval"]))
    return store


def read_pcm(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wav:
        rate, channels, width = wav.getframerate(), wav.getnchannels(), wav.getsampwidth()
        if (rate, channels, width) != (INPUT_SAMPLE_RATE, 1, 2):
            sys.exit(
                f"{path} is {rate} Hz, {channels} ch, {width * 8}-bit. Need 16000 Hz mono 16-bit.\n"
                f"ffmpeg -i {path} -ac 1 -ar 16000 -sample_fmt s16 {path.stem}_16k.wav"
            )
        return wav.readframes(wav.getnframes())


class TurnReport:
    def __init__(self) -> None:
        self.audio_sent_at: float | None = None
        self.first_reply_audio_at: float | None = None
        self.turn_complete_at: float | None = None
        self.heard: list[str] = []
        self.said: list[str] = []
        self.reply_audio = bytearray()

    def note(self, event: Event) -> None:
        now = time.perf_counter()
        if event.input_transcription and event.input_transcription.text:
            self.heard.append(event.input_transcription.text)
        if event.output_transcription and event.output_transcription.text:
            self.said.append(event.output_transcription.text)
        for call in event.get_function_calls():
            print(f"  tool call  {call.name}({call.args})")
        for response in event.get_function_responses():
            print(f"  tool result {response.name} -> {response.response}")
        for part in (event.content.parts if event.content else []) or []:
            if part.inline_data and (part.inline_data.mime_type or "").startswith("audio"):
                if self.first_reply_audio_at is None:
                    self.first_reply_audio_at = now
                self.reply_audio.extend(part.inline_data.data or b"")
        if event.interrupted:
            print("  interrupted by the trader")
        if event.turn_complete:
            self.turn_complete_at = now

    def print_summary(self) -> None:
        print(f"  heard: {''.join(self.heard).strip()!r}")
        print(f"  said:  {''.join(self.said).strip()!r}")
        if self.audio_sent_at is None:
            return
        if self.first_reply_audio_at is not None:
            print(f"  latency to first reply audio: {_ms(self.audio_sent_at, self.first_reply_audio_at)} ms")
        if self.turn_complete_at is not None:
            print(f"  latency to turn complete:     {_ms(self.audio_sent_at, self.turn_complete_at)} ms")


def _ms(start: float, end: float) -> int:
    return int((end - start) * 1000)


async def send_audio(queue: LiveRequestQueue, pcm: bytes, report: TurnReport) -> None:
    bytes_per_chunk = INPUT_SAMPLE_RATE * 2 * CHUNK_MILLISECONDS // 1000
    for offset in range(0, len(pcm), bytes_per_chunk):
        queue.send_realtime(types.Blob(data=pcm[offset : offset + bytes_per_chunk], mime_type=INPUT_AUDIO_MIME_TYPE))
        await asyncio.sleep(CHUNK_MILLISECONDS / 1000)
    queue.send_audio_stream_end()
    report.audio_sent_at = time.perf_counter()


async def consume_until_turn_complete(events, observer: ReadBackObserver, report: TurnReport) -> bool:
    """Returns False if the stream ended or went idle before the turn completed."""
    while True:
        try:
            event = await asyncio.wait_for(anext(events), timeout=IDLE_TIMEOUT_SECONDS)
        except StopAsyncIteration:
            return False
        except TimeoutError:
            print("  no events for a while, giving up on this turn")
            return False
        report.note(event)
        recorded = observer.observe(event)
        if recorded:
            print(f"  read-back recorded for entry {recorded}")
        if event.turn_complete:
            return True


async def main(wav_path: Path, then_say: str | None, save_reply: Path | None, language: str | None) -> None:
    pcm = read_pcm(wav_path)
    store = seeded_store()
    tools = SalesTools(store)
    observer = ReadBackObserver(tools)
    runner = InMemoryRunner(agent=build_agent(tools), app_name="fincount")
    session = await runner.session_service.create_session(app_name="fincount", user_id="trader")
    queue = LiveRequestQueue()
    events = runner.run_live(
        user_id="trader",
        session_id=session.id,
        live_request_queue=queue,
        run_config=build_run_config(language),
    )

    print(f"turn 1: streaming {wav_path.name} ({len(pcm) / (INPUT_SAMPLE_RATE * 2):.1f} s)")
    report = TurnReport()
    sender = asyncio.create_task(send_audio(queue, pcm, report))
    completed = await consume_until_turn_complete(events, observer, report)
    await sender
    report.print_summary()

    if then_say and completed:
        print(f"turn 2: trader says {then_say!r}")
        follow_up = TurnReport()
        queue.send_content(types.Content(role="user", parts=[types.Part(text=then_say)]))
        follow_up.audio_sent_at = time.perf_counter()
        await consume_until_turn_complete(events, observer, follow_up)
        follow_up.print_summary()
        report.reply_audio.extend(follow_up.reply_audio)

    queue.close()
    await runner.close()

    if save_reply and report.reply_audio:
        with wave.open(str(save_reply), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(OUTPUT_SAMPLE_RATE)
            out.writeframes(bytes(report.reply_audio))
        print(f"reply audio saved to {save_reply}")

    print("entries:")
    for entry in store.list_entries():
        print(f"  {entry.entry_id} {entry.state:<18} {entry.buyer_name} {entry.fish_name} {entry.kilograms} kg @ {entry.rate_per_kilogram} {entry.payment_mode}")
    print("action log:")
    for line in store.list_actions():
        print(f"  {line.action:<22} {line.duration_milliseconds} ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("wav", type=Path)
    parser.add_argument("--then-say", help="text the trader says after the read-back, e.g. sari")
    parser.add_argument("--save-reply", type=Path, help="write the agent's reply audio to this WAV")
    parser.add_argument("--language", help="output speech language code, e.g. ta-IN; omit to let the model follow the trader")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.wav, arguments.then_say, arguments.save_reply, arguments.language))
