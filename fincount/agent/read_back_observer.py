"""Marks an entry as read back only after the model has actually produced output
for it. This runs in the runtime, watching the event stream, so the model has no
way to claim a read-back it never spoke.

Sequence it watches for, per entry:
  tool response from propose_sale / correct_sale / reopen_entry  -> remember entry_id
  model output (audio or text)                                    -> remember it spoke
  turn_complete after it spoke                                    -> record_read_back

With audio input the Live API can emit a turn_complete between the tool
response and the read-back audio. A pending entry therefore survives turn
boundaries until the model has actually spoken; only a new proposal replaces it.
"""

from google.adk.events import Event

from fincount.tools.sales_tools import SalesTools

TOOLS_THAT_NEED_A_READ_BACK = frozenset({"propose_sale", "correct_sale", "reopen_entry"})
PAYMENT_TOOLS = frozenset({"record_payment"})


class ReadBackObserver:
    def __init__(self, tools: SalesTools) -> None:
        self._tools = tools
        self._pending_entry_id: str | None = None
        self._pending_payment_id: str | None = None
        self._model_spoke = False

    @property
    def pending_entry_id(self) -> str | None:
        return self._pending_entry_id

    def observe(self, event: Event) -> str | None:
        """Feed every event from run_live. Returns the entry id when a read-back
        was recorded, otherwise None."""
        self._note_tool_responses(event)
        self._note_model_output(event)
        if not event.turn_complete:
            return None
        return self._close_turn()

    def _note_tool_responses(self, event: Event) -> None:
        for response in event.get_function_responses():
            payload = response.response or {}
            if response.name in TOOLS_THAT_NEED_A_READ_BACK:
                self._pending_entry_id = payload.get("entry_id")
                self._model_spoke = False
            elif response.name in PAYMENT_TOOLS and payload.get("payment_id"):
                self._pending_payment_id = payload["payment_id"]
                self._model_spoke = False

    def _note_model_output(self, event: Event) -> None:
        if event.author == "user" or event.content is None:
            return
        if _has_spoken_output(event):
            self._model_spoke = True

    def _close_turn(self) -> str | None:
        if not self._model_spoke:
            return None  # keep waiting: the read-back may come in the next turn
        entry_id, payment_id = self._pending_entry_id, self._pending_payment_id
        if entry_id is None and payment_id is None:
            return None
        self._pending_entry_id = self._pending_payment_id = None
        self._model_spoke = False
        if payment_id is not None:
            self._tools.record_payment_read_back(payment_id)
        if entry_id is not None:
            self._tools.record_read_back(entry_id)
        return entry_id or payment_id


def _has_spoken_output(event: Event) -> bool:
    if event.output_transcription is not None and event.output_transcription.text:
        return True
    for part in event.content.parts or []:
        if part.inline_data is not None and (part.inline_data.mime_type or "").startswith("audio"):
            return True
        if part.text:
            return True
    return False
