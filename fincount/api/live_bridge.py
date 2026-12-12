"""Translates ADK live events into the small set of messages the web client
understands, and measures reply latency per turn. Pure: no sockets, no model."""

import re
import time

from google.adk.events import Event

MARKUP = re.compile(r"<[^>]*>?|\{[^}]*\}?")  # <no speech>, </speakers>, {pause}, {background}, even when split across chunks

Message = dict | bytes


class TurnClock:
    """Reply latency: from the moment the trader finished to the first reply audio.

    "Finished" is the button release or a typed message when the client reports
    one (`speech_ended`), otherwise the last transcribed words (`heard`).

    The Live API ends a turn after a tool call and speaks the read-back in the
    next one, so the start mark has to survive a turn that produced no audio.
    It is cleared only once a reply has actually been spoken.
    """

    def __init__(self, now=time.perf_counter) -> None:
        self._now = now
        self._finished_at: float | None = None
        self._finish_is_explicit = False
        self._first_audio_at: float | None = None

    def speech_ended(self) -> None:
        """The client says the trader stopped: button released, or text sent."""
        if self._first_audio_at is not None:
            return  # a reply is already playing; this belongs to the next exchange
        self._finished_at = self._now()
        self._finish_is_explicit = True

    def heard(self) -> None:
        """Transcribed words arrived. Used only when the client gave no explicit mark,
        and never after the reply started, since transcripts can trail the audio."""
        if self._finish_is_explicit or self._first_audio_at is not None:
            return
        self._finished_at = self._now()

    def reply_audio(self) -> None:
        if self._first_audio_at is None:
            self._first_audio_at = self._now()

    def latency_milliseconds(self) -> int | None:
        if self._finished_at is None or self._first_audio_at is None:
            return None
        return round((self._first_audio_at - self._finished_at) * 1000)

    def turn_completed(self) -> None:
        """Start afresh only after a turn that spoke; a silent turn keeps the mark."""
        if self._first_audio_at is None:
            return
        self._finished_at = None
        self._finish_is_explicit = False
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
        clock.turn_completed()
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
