"""Translates ADK live events into the small set of messages the web client
understands, and measures reply latency per turn. Pure: no sockets, no model."""

import re
import time

from google.adk.events import Event

MARKUP = re.compile(r"<[^>]*>?|\{[^}]*\}?")  # <no speech>, </speakers>, {pause}, {background}, even when split across chunks

Message = dict | bytes


class TurnClock:
    """Latency = time from the trader's last heard words to the first reply audio."""

    def __init__(self, now=time.perf_counter) -> None:
        self._now = now
        self._last_heard_at: float | None = None
        self._first_audio_at: float | None = None

    def heard(self) -> None:
        self._last_heard_at = self._now()

    def reply_audio(self) -> None:
        if self._first_audio_at is None:
            self._first_audio_at = self._now()

    def latency_milliseconds(self) -> int | None:
        if self._last_heard_at is None or self._first_audio_at is None:
            return None
        return round((self._first_audio_at - self._last_heard_at) * 1000)

    def next_turn(self) -> None:
        self._last_heard_at = None
        self._first_audio_at = None


def translate(event: Event, clock: TurnClock) -> list[Message]:
    messages: list[Message] = []
    messages.extend(_transcripts(event, clock))
    messages.extend(_tool_messages(event))
    messages.extend(_audio(event, clock))
    if event.interrupted:
        messages.append({"type": "interrupted"})
    if event.turn_complete:
        messages.append({"type": "turn_complete", "latency_ms": clock.latency_milliseconds()})
        clock.next_turn()
    return messages


def _transcripts(event: Event, clock: TurnClock) -> list[Message]:
    messages: list[Message] = []
    if event.input_transcription and event.input_transcription.text:
        clock.heard()
        messages.append({"type": "heard", "text": event.input_transcription.text})
    if event.output_transcription:
        spoken = clean_transcript(event.output_transcription.text)
        if spoken:
            messages.append({"type": "said", "text": spoken})
    return messages


def clean_transcript(text: str | None) -> str:
    """The model marks silent turns and speaker changes with tokens like <no speech>,
    </speakers> or {pause}; strip them so only words reach the screen."""
    if not text:
        return ""
    return MARKUP.sub("", text).strip()


def _tool_messages(event: Event) -> list[Message]:
    messages: list[Message] = []
    for call in event.get_function_calls():
        messages.append({"type": "tool_call", "name": call.name, "args": dict(call.args or {})})
    for response in event.get_function_responses():
        messages.append({"type": "tool_result", "name": response.name, "result": dict(response.response or {})})
    return messages


def _audio(event: Event, clock: TurnClock) -> list[Message]:
    if event.content is None:
        return []
    chunks: list[Message] = []
    for part in event.content.parts or []:
        blob = part.inline_data
        if blob is None or not (blob.mime_type or "").startswith("audio") or not blob.data:
            continue
        clock.reply_audio()
        chunks.append(blob.data)
    return chunks
