from datetime import datetime, timezone

import pytest

from fincount.domain.lifecycle import (
    CommitGateError,
    InvalidTransitionError,
    assert_commit_gate_open,
    transition,
)
from fincount.domain.models import EntryState, PaymentMode, SaleEntry

AT = datetime(2026, 12, 1, 5, 30, tzinfo=timezone.utc)


def complete_entry(state: EntryState = EntryState.DRAFTED) -> SaleEntry:
    return SaleEntry(
        entry_id="e1",
        created_at=AT,
        buyer_name="Selvi",
        fish_name="sankara",
        kilograms=10,
        rate_per_kilogram=380,
        payment_mode=PaymentMode.CASH,
        state=state,
    )


def test_happy_path_stamps_each_step():
    entry = transition(complete_entry(), EntryState.READ_BACK, AT)
    entry = transition(entry, EntryState.CONFIRMED, AT)
    entry = transition(entry, EntryState.COMMITTED, AT)
    assert entry.read_back_spoken_at == AT
    assert entry.confirmed_at == AT
    assert entry.committed_at == AT


def test_cannot_skip_read_back():
    with pytest.raises(InvalidTransitionError):
        transition(complete_entry(), EntryState.CONFIRMED, AT)


def test_cannot_commit_from_draft():
    with pytest.raises(InvalidTransitionError):
        transition(complete_entry(), EntryState.COMMITTED, AT)


def test_cancelled_is_terminal():
    cancelled = complete_entry(EntryState.CANCELLED)
    with pytest.raises(InvalidTransitionError):
        transition(cancelled, EntryState.DRAFTED, AT)


def test_commit_gate_rejects_unconfirmed_entry():
    with pytest.raises(CommitGateError):
        assert_commit_gate_open(complete_entry(EntryState.READ_BACK))


def test_commit_gate_rejects_confirmed_entry_without_read_back_timestamp():
    forged = complete_entry(EntryState.CONFIRMED).model_copy(update={"confirmed_at": AT})
    with pytest.raises(CommitGateError, match="never read back"):
        assert_commit_gate_open(forged)


def test_commit_gate_rejects_incomplete_entry():
    entry = transition(complete_entry(), EntryState.READ_BACK, AT)
    entry = transition(entry, EntryState.CONFIRMED, AT).model_copy(update={"rate_per_kilogram": None})
    with pytest.raises(CommitGateError, match="missing"):
        assert_commit_gate_open(entry)


def test_commit_gate_opens_after_read_back_and_confirmation():
    entry = transition(complete_entry(), EntryState.READ_BACK, AT)
    entry = transition(entry, EntryState.CONFIRMED, AT)
    assert_commit_gate_open(entry)
