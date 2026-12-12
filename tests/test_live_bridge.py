from google.adk.events import Event
from google.genai import types

from fincount.api.live_bridge import TurnClock, translate


class FakeNow:
    def __init__(self) -> None:
        self.value = 100.0

    def __call__(self) -> float:
        return self.value


def model_event(**fields) -> Event:
    return Event(author="fincount_rush_mode", **fields)


def test_transcripts_become_heard_and_said():
    clock = TurnClock(FakeNow())
    event = model_event(
        input_transcription=types.Transcription(text="Selvi-ku sankara"),
        output_transcription=types.Transcription(text="Selvi-ku sankara 10 kilo"),
    )
    assert translate(event, clock) == [
        {"type": "heard", "text": "Selvi-ku sankara"},
        {"type": "said", "text": "Selvi-ku sankara 10 kilo"},
    ]


def test_tool_calls_and_results_are_reported():
    clock = TurnClock(FakeNow())
    call = types.Part(function_call=types.FunctionCall(name="propose_sale", args={"fish_name": "sankara"}))
    result = types.Part(function_response=types.FunctionResponse(name="propose_sale", response={"entry_id": "e1"}))
    event = model_event(content=types.Content(role="model", parts=[call, result]))
    assert translate(event, clock) == [
        {"type": "tool_call", "name": "propose_sale", "args": {"fish_name": "sankara"}},
        {"type": "tool_result", "name": "propose_sale", "result": {"entry_id": "e1"}},
    ]


def test_audio_is_passed_through_and_latency_measured():
    now = FakeNow()
    clock = TurnClock(now)
    translate(model_event(input_transcription=types.Transcription(text="sankara 10 kilo")), clock)
    now.value += 0.8
    audio = types.Part(inline_data=types.Blob(data=b"\x01\x02", mime_type="audio/pcm;rate=24000"))
    assert translate(model_event(content=types.Content(parts=[audio])), clock) == [b"\x01\x02"]
    now.value += 1.0
    assert translate(model_event(turn_complete=True), clock) == [{"type": "turn_complete", "latency_ms": 800}]
    assert clock.latency_milliseconds() is None


def test_turn_without_audio_reports_no_latency():
    clock = TurnClock(FakeNow())
    assert translate(model_event(turn_complete=True), clock) == [{"type": "turn_complete", "latency_ms": None}]


def test_markup_tokens_are_stripped_from_what_the_model_said():
    clock = TurnClock(FakeNow())
    silent = model_event(output_transcription=types.Transcription(text="<no speech>{pause}"))
    assert translate(silent, clock) == []
    tail = model_event(output_transcription=types.Transcription(text="Total 3800. </speakers>"))
    assert translate(tail, clock) == [{"type": "said", "text": "Total 3800."}]
    split = model_event(output_transcription=types.Transcription(text="<no"))
    assert translate(split, clock) == []


def _audio_event() -> Event:
    audio = types.Part(inline_data=types.Blob(data=b"\x01\x02", mime_type="audio/pcm;rate=24000"))
    return model_event(content=types.Content(parts=[audio]))


def _turn_latencies(messages) -> list:
    return [m["latency_ms"] for m in messages if isinstance(m, dict) and m["type"] == "turn_complete"]


def test_latency_survives_the_turn_boundary_after_a_tool_call():
    """The Live API completes a turn after the tool call and speaks the read-back in
    the next one. The counter used to forget when the trader spoke and show nothing."""
    now = FakeNow()
    clock = TurnClock(now)
    translate(model_event(input_transcription=types.Transcription(text="Selvi akka-ku sankara 10 kilo")), clock)
    now.value += 0.5
    call = types.Part(function_call=types.FunctionCall(name="propose_sale", args={}))
    translate(model_event(content=types.Content(role="model", parts=[call])), clock)
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [None]
    now.value += 1.2
    translate(_audio_event(), clock)
    now.value += 2.0
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [1700]


def test_button_release_is_the_start_mark_and_later_transcripts_do_not_move_it():
    now = FakeNow()
    clock = TurnClock(now)
    clock.speech_ended()
    now.value += 0.4
    translate(model_event(input_transcription=types.Transcription(text="Selvi akka-ku")), clock)
    now.value += 1.1
    translate(_audio_event(), clock)
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [1500]


def test_a_transcript_that_trails_the_reply_is_ignored():
    now = FakeNow()
    clock = TurnClock(now)
    translate(model_event(input_transcription=types.Transcription(text="sankara")), clock)
    now.value += 1.0
    translate(_audio_event(), clock)
    now.value += 0.3
    translate(model_event(input_transcription=types.Transcription(text=" 10 kilo")), clock)
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [1000]


def test_each_exchange_is_timed_on_its_own():
    now = FakeNow()
    clock = TurnClock(now)
    clock.speech_ended()
    now.value += 1.0
    translate(_audio_event(), clock)
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [1000]
    now.value += 5.0
    clock.speech_ended()  # the trader taps "sari"
    now.value += 0.7
    translate(_audio_event(), clock)
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [700]


def test_a_release_during_the_reply_does_not_shorten_that_reply():
    now = FakeNow()
    clock = TurnClock(now)
    clock.speech_ended()
    now.value += 1.0
    translate(_audio_event(), clock)
    now.value += 0.5
    clock.speech_ended()  # barge-in while the read-back is playing
    assert _turn_latencies(translate(model_event(turn_complete=True), clock)) == [1000]
