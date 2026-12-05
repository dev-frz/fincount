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
