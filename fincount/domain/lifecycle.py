"""Entry lifecycle. Every state change goes through `transition`, which is the single
place that knows which moves are legal. Tools call this; the model never sees it."""

from datetime import datetime

from fincount.domain.models import EntryState, SaleEntry


class InvalidTransitionError(Exception):
    def __init__(self, entry: SaleEntry, target: EntryState) -> None:
        super().__init__(f"entry {entry.entry_id}: {entry.state} -> {target} is not allowed")
        self.entry = entry
        self.target = target


class CommitGateError(Exception):
    """Raised when something tries to write stock or credit without the gate."""


ALLOWED_TRANSITIONS: dict[EntryState, frozenset[EntryState]] = {
    EntryState.DRAFTED: frozenset({EntryState.READ_BACK, EntryState.CANCELLED}),
    EntryState.READ_BACK: frozenset(
        {
            EntryState.CONFIRMED,
            EntryState.HELD_FOR_APPROVAL,
            EntryState.FLAGGED_INCOMPLETE,
            EntryState.DRAFTED,
            EntryState.CANCELLED,
        }
    ),
    EntryState.HELD_FOR_APPROVAL: frozenset({EntryState.CONFIRMED, EntryState.CANCELLED}),
    EntryState.FLAGGED_INCOMPLETE: frozenset({EntryState.DRAFTED, EntryState.CANCELLED}),
    EntryState.CONFIRMED: frozenset({EntryState.COMMITTED, EntryState.CANCELLED}),
    EntryState.COMMITTED: frozenset({EntryState.CANCELLED}),
    EntryState.CANCELLED: frozenset(),
}


def transition(entry: SaleEntry, target: EntryState, at: datetime) -> SaleEntry:
    if target not in ALLOWED_TRANSITIONS[entry.state]:
        raise InvalidTransitionError(entry, target)
    stamps = _timestamps_for(target, at)
    return entry.model_copy(update={"state": target, **stamps})


def assert_commit_gate_open(entry: SaleEntry) -> None:
    """The one rule the reviewers asked for: no stock or credit write without a
    spoken read-back and a confirmation."""
    if entry.state != EntryState.CONFIRMED:
        raise CommitGateError(f"entry {entry.entry_id} is {entry.state}, not confirmed")
    if entry.read_back_spoken_at is None:
        raise CommitGateError(f"entry {entry.entry_id} was never read back")
    if entry.confirmed_at is None:
        raise CommitGateError(f"entry {entry.entry_id} has no confirmation time")
    if not entry.is_complete():
        raise CommitGateError(f"entry {entry.entry_id} is missing {entry.missing_fields()}")


def _timestamps_for(target: EntryState, at: datetime) -> dict[str, datetime]:
    if target == EntryState.READ_BACK:
        return {"read_back_spoken_at": at}
    if target == EntryState.CONFIRMED:
        return {"confirmed_at": at}
    if target == EntryState.COMMITTED:
        return {"committed_at": at}
    return {}
