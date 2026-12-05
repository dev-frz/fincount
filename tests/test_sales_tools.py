import pytest

from fincount.domain.lifecycle import CommitGateError, InvalidTransitionError
from fincount.domain.models import EntryState


def stock_left(store, fish_name: str) -> float:
    return next(item for item in store.list_stock() if item.fish_name == fish_name).kilograms_available


def test_propose_sale_touches_nothing(tools, store, selvi_credit_sale):
    result = tools.propose_sale(**selvi_credit_sale)
    assert result["state"] == EntryState.DRAFTED
    assert result["read_back"] == "Selvi-ku sankara 10 kilo, 380 rate, kadan. Total 3800"
    assert result["needs_explicit_confirmation"] is True
    assert stock_left(store, "sankara") == 100
    assert store.get_buyer("Selvi").outstanding_dues == 1000


def test_cash_sale_commits_on_silence(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "payment_mode": "rokkam"})
    tools.record_read_back(proposed["entry_id"])
    confirmed = tools.confirm_sale(proposed["entry_id"], explicit=False)
    assert confirmed["committed"] is True
    assert stock_left(store, "sankara") == 90
    assert store.get_buyer("Selvi").outstanding_dues == 1000


def test_credit_sale_waits_for_spoken_confirmation(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    tools.record_read_back(proposed["entry_id"])
    silent = tools.confirm_sale(proposed["entry_id"], explicit=False)
    assert silent["committed"] is False
    assert stock_left(store, "sankara") == 100
    spoken = tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert spoken["committed"] is True
    assert store.get_buyer("Selvi").outstanding_dues == 4800


def test_confirm_without_read_back_is_refused_with_a_reason(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    refused = tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert refused["committed"] is False and "read_back" in refused["reason"]
    assert store.get_entry(proposed["entry_id"]).state == EntryState.DRAFTED
    assert stock_left(store, "sankara") == 100


def test_over_limit_credit_goes_to_owner(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "buyer_name": "Kumar", "kilograms": 2})
    tools.record_read_back(proposed["entry_id"])
    held = tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert held["state"] == EntryState.HELD_FOR_APPROVAL
    assert held["over_limit_by"] == 660
    assert stock_left(store, "sankara") == 100

    approved = tools.resolve_owner_approval(held["approval_id"], approved=True)
    assert approved["state"] == EntryState.COMMITTED
    assert stock_left(store, "sankara") == 98
    assert store.get_buyer("Kumar").outstanding_dues == 2660


def test_owner_rejection_cancels_without_writes(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "buyer_name": "Kumar", "kilograms": 2})
    tools.record_read_back(proposed["entry_id"])
    held = tools.confirm_sale(proposed["entry_id"], explicit=True)
    rejected = tools.resolve_owner_approval(held["approval_id"], approved=False)
    assert rejected["state"] == EntryState.CANCELLED
    assert stock_left(store, "sankara") == 100
    assert store.get_buyer("Kumar").outstanding_dues == 1900


def test_incomplete_entry_is_flagged_not_committed(tools, store):
    proposed = tools.propose_sale(buyer_name="Selvi", fish_name="sankara", kilograms=10)
    assert proposed["missing_fields"] == ["rate_per_kilogram", "payment_mode"]
    tools.record_read_back(proposed["entry_id"])
    flagged = tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert flagged["state"] == EntryState.FLAGGED_INCOMPLETE
    assert [entry.entry_id for entry in tools.incomplete_entries()] == [proposed["entry_id"]]
    listed = tools.list_incomplete_entries()
    assert listed["count"] == 1
    assert listed["entries"][0]["missing_fields"] == ["rate_per_kilogram", "payment_mode"]


def test_follow_up_completes_a_flagged_entry(tools, store):
    proposed = tools.propose_sale(buyer_name="Selvi", fish_name="sankara", kilograms=10)
    tools.record_read_back(proposed["entry_id"])
    tools.confirm_sale(proposed["entry_id"], explicit=True)
    tools.reopen_entry(proposed["entry_id"])
    tools.correct_sale(proposed["entry_id"], rate_per_kilogram=380, payment_mode="cash")
    tools.record_read_back(proposed["entry_id"])
    done = tools.confirm_sale(proposed["entry_id"])
    assert done["committed"] is True
    assert stock_left(store, "sankara") == 90


def test_spoken_correction_requires_a_fresh_read_back(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    tools.record_read_back(proposed["entry_id"])
    corrected = tools.correct_sale(proposed["entry_id"], kilograms=12)
    assert corrected["changed"] == ["kilograms"]
    assert corrected["read_back"].startswith("Selvi-ku sankara 12 kilo")
    assert tools.confirm_sale(proposed["entry_id"], explicit=True)["committed"] is False


def test_cancel_last_entry_reverses_a_commit(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**selvi_credit_sale)
    tools.record_read_back(proposed["entry_id"])
    tools.confirm_sale(proposed["entry_id"], explicit=True)
    cancelled = tools.cancel_last_entry()
    assert cancelled["cancelled"] is True
    assert stock_left(store, "sankara") == 100
    assert store.get_buyer("Selvi").outstanding_dues == 1000


def test_duplicate_is_warned_not_blocked(tools, clock, selvi_credit_sale):
    first = tools.propose_sale(**selvi_credit_sale)
    clock.advance(30)
    second = tools.propose_sale(**selvi_credit_sale)
    assert first["possible_duplicate"] is False
    assert second["possible_duplicate"] is True


def test_fish_alias_and_stock_check(tools):
    assert tools.check_stock("Red Snapper") == {
        "found": True,
        "fish_name": "sankara",
        "kilograms_available": 100,
    }
    assert tools.check_stock("vaaval")["found"] is False
    proposed = tools.propose_sale(fish_name="sangara", kilograms=1)
    assert proposed["read_back"].startswith("sankara 1 kilo")


def test_day_summary_and_action_log(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "payment_mode": "cash"})
    tools.record_read_back(proposed["entry_id"])
    tools.confirm_sale(proposed["entry_id"])
    summary = tools.generate_day_summary()
    assert summary["entries_committed"] == 1
    assert summary["cash_total"] == 3800
    assert summary["credit_total"] == 0
    assert summary["stock_left"]["sankara"] == 90
    actions = [line.action for line in store.list_actions()]
    assert actions == ["propose_sale", "record_read_back", "confirm_sale", "generate_day_summary"]
    assert all(line.duration_milliseconds is not None for line in store.list_actions())


def test_only_rush_tools_are_exposed_to_the_model(tools):
    names = {function.__name__ for function in tools.agent_tool_functions()}
    assert "record_read_back" not in names
    assert "resolve_owner_approval" not in names
    assert {"propose_sale", "confirm_sale", "correct_sale", "cancel_last_entry"} <= names


def test_payment_needs_a_read_back_before_it_touches_dues(tools, store):
    pending = tools.record_payment("Selvi", 600)
    assert pending["read_back"] == "Selvi 600 kuduthanga. Baaki 400"
    assert store.get_buyer("Selvi").outstanding_dues == 1000
    refused = tools.confirm_payment(pending["payment_id"])
    assert refused["settled"] is False and "read_back" in refused["reason"]
    tools.record_payment_read_back(pending["payment_id"])
    settled = tools.confirm_payment(pending["payment_id"])
    assert settled["status"] == "settled" and settled["settled"] is True
    assert store.get_buyer("Selvi").outstanding_dues == 400
    assert tools.confirm_payment(pending["payment_id"])["reason"] == "payment is already settled"


def test_payment_above_dues_is_an_advance(tools, store):
    pending = tools.record_payment("Selvi", 1500)
    assert pending["advance"] is True and pending["dues_after"] == -500


def test_payment_from_unknown_buyer_is_not_recorded(tools, store):
    assert tools.record_payment("Nobody", 100) == {"known_buyer": False, "buyer_name": "Nobody"}
    assert store.list_payments() == []


def test_summary_includes_payments_and_dues(tools, store):
    pending = tools.record_payment("Kumar", 900)
    tools.record_payment_read_back(pending["payment_id"])
    tools.confirm_payment(pending["payment_id"])
    summary = tools.generate_day_summary()
    assert summary["payments_received"] == 900
    assert summary["dues"] == {"Kumar": 1000, "Selvi": 1000}


def test_credit_sale_to_selvi_akka_updates_selvis_dues(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "buyer_name": "Selvi akka"})
    assert proposed["read_back"].startswith("Selvi-ku")
    tools.record_read_back(proposed["entry_id"])
    tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert store.get_buyer("Selvi").outstanding_dues == 4800
    payment = tools.record_payment("selvi AKKA", 800)
    assert payment["known_buyer"] is True and payment["dues_after"] == 4000


def test_cash_sale_below_base_price_waits_for_the_owner_even_on_silence(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "payment_mode": "cash", "rate_per_kilogram": 300})
    assert proposed["below_base_rate"] is True and proposed["base_rate"] == 350
    tools.record_read_back(proposed["entry_id"])
    held = tools.confirm_sale(proposed["entry_id"], explicit=False)
    assert held["state"] == EntryState.HELD_FOR_APPROVAL
    assert held["reasons"] == ["below_base_rate"]
    assert stock_left(store, "sankara") == 100
    approval = store.get_approval(held["approval_id"])
    assert approval.fish_name == "sankara" and approval.rate_per_kilogram == 300 and approval.base_rate == 350
    tools.resolve_owner_approval(held["approval_id"], approved=True)
    assert stock_left(store, "sankara") == 90


def test_over_limit_and_below_base_make_one_approval_with_both_reasons(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "buyer_name": "Kumar", "kilograms": 2, "rate_per_kilogram": 300})
    tools.record_read_back(proposed["entry_id"])
    held = tools.confirm_sale(proposed["entry_id"], explicit=True)
    assert held["reasons"] == ["credit_over_limit", "below_base_rate"]
    assert len(store.list_pending_approvals()) == 1


def test_owner_sets_base_rate_and_summary_shows_opening_sold_left(tools, store, selvi_credit_sale):
    tools.set_base_rate("red snapper", 390)
    proposed = tools.propose_sale(**{**selvi_credit_sale, "payment_mode": "cash"})
    assert proposed["below_base_rate"] is True
    tools.set_base_rate("sankara", None)
    tools.record_read_back(proposed["entry_id"])
    assert tools.confirm_sale(proposed["entry_id"])["committed"] is True
    assert tools.generate_day_summary()["stock"]["sankara"] == {"opening": 100, "sold": 10, "left": 90, "base_rate": None}


def test_confirming_a_held_entry_again_creates_no_second_approval(tools, store, selvi_credit_sale):
    proposed = tools.propose_sale(**{**selvi_credit_sale, "payment_mode": "cash", "rate_per_kilogram": 300})
    tools.record_read_back(proposed["entry_id"])
    first = tools.confirm_sale(proposed["entry_id"], explicit=False)   # silence timer
    second = tools.confirm_sale(proposed["entry_id"], explicit=True)   # then the trader says yes
    assert first["state"] == EntryState.HELD_FOR_APPROVAL
    assert second["committed"] is False and "already waiting" in second["reason"]
    assert len(store.list_pending_approvals()) == 1
    tools.resolve_owner_approval(first["approval_id"], approved=True)
    assert tools.confirm_sale(proposed["entry_id"], explicit=True)["reason"] == "already committed"
