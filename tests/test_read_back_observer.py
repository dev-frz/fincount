from google.adk.events import Event
from google.genai import types

from fincount.agent.read_back_observer import ReadBackObserver
from fincount.domain.models import EntryState


def tool_response_event(name: str, response: dict) -> Event:
    part = types.Part(function_response=types.FunctionResponse(name=name, response=response))
    return Event(author="fincount_rush_mode", content=types.Content(role="model", parts=[part]))


def audio_event() -> Event:
    part = types.Part(inline_data=types.Blob(data=b"\x00\x00", mime_type="audio/pcm;rate=24000"))
    return Event(author="fincount_rush_mode", content=types.Content(role="model", parts=[part]), partial=True)


def turn_complete_event() -> Event:
    return Event(author="fincount_rush_mode", turn_complete=True)


def test_read_back_recorded_after_tool_response_audio_and_turn_complete(tools, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    observer = ReadBackObserver(tools)
    assert observer.observe(tool_response_event("propose_sale", proposed)) is None
    assert observer.observe(audio_event()) is None
    assert observer.observe(turn_complete_event()) == proposed["entry_id"]
    assert tools.confirm_sale(proposed["entry_id"], explicit=True)["committed"] is True


def test_no_read_back_when_model_stayed_silent(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("propose_sale", proposed))
    assert observer.observe(turn_complete_event()) is None
    assert store.get_entry(proposed["entry_id"]).state == EntryState.DRAFTED


def test_other_tools_do_not_trigger_a_read_back(tools):
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("check_stock", {"found": True, "fish_name": "sankara"}))
    observer.observe(audio_event())
    assert observer.observe(turn_complete_event()) is None


def test_user_audio_does_not_count_as_the_model_speaking(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("propose_sale", proposed))
    trader_audio = types.Part(inline_data=types.Blob(data=b"\x00", mime_type="audio/pcm"))
    observer.observe(Event(author="user", content=types.Content(role="user", parts=[trader_audio])))
    assert observer.observe(turn_complete_event()) is None
    assert store.get_entry(proposed["entry_id"]).state == EntryState.DRAFTED


def test_turn_boundary_between_tool_result_and_speech_does_not_lose_the_entry(tools, store, selvi_credit_sale):
    """With audio input the Live API emits turn_complete right after the tool
    response, before the read-back audio. The entry must still be recorded."""
    proposed = tools.propose_sale(**selvi_credit_sale)
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("propose_sale", proposed))
    assert observer.observe(turn_complete_event()) is None
    observer.observe(audio_event())
    assert observer.observe(turn_complete_event()) == proposed["entry_id"]
    assert store.get_entry(proposed["entry_id"]).state == EntryState.READ_BACK


def test_a_second_turn_complete_after_recording_does_not_record_twice(tools, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("propose_sale", proposed))
    observer.observe(audio_event())
    assert observer.observe(turn_complete_event()) == proposed["entry_id"]
    assert observer.observe(turn_complete_event()) is None


def test_payment_read_back_is_recorded_after_the_model_speaks(tools, store):
    pending = tools.record_payment("Selvi", 600)
    observer = ReadBackObserver(tools)
    observer.observe(tool_response_event("record_payment", pending))
    observer.observe(audio_event())
    assert observer.observe(turn_complete_event()) == pending["payment_id"]
    assert store.get_payment(pending["payment_id"]).read_back_spoken_at is not None
    assert tools.confirm_payment(pending["payment_id"])["status"] == "settled"
