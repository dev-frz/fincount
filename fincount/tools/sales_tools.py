"""The functions the agent calls. Each returns a plain dict, which is what ADK hands
back to the model. Every call is appended to the action log with its duration.

Two things the model cannot do from here:
1. Write stock or dues without a read-back and a confirmation (commit gate).
2. Mark its own read-back as spoken. The runtime calls `record_read_back` after the
   audio for that turn has actually been sent; it is not in `agent_tool_functions()`.
"""

import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from fincount.domain.lifecycle import CommitGateError, InvalidTransitionError, assert_commit_gate_open, transition
from fincount.domain.models import (
    ActionLogLine,
    ApprovalReason,
    ApprovalStatus,
    EntryState,
    OwnerApproval,
    Payment,
    PaymentMode,
    PaymentStatus,
    SaleEntry,
)
from fincount.domain.rules import (
    decide_credit,
    find_buyer,
    find_stock_item,
    is_below_base_rate,
    is_duplicate,
    needs_explicit_confirmation,
    payment_read_back,
    read_back_phrase,
)
from fincount.domain.store import SalesStore

Clock = Callable[[], datetime]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SalesTools:
    def __init__(self, store: SalesStore, clock: Clock = utc_now, language: str = "ta") -> None:
        self._store = store
        self._clock = clock
        self._language = language

    def agent_tool_functions(self) -> list[Callable]:
        """Exactly the functions registered with the ADK agent."""
        return [
            self.propose_sale,
            self.confirm_sale,
            self.correct_sale,
            self.check_stock,
            self.check_buyer_credit,
            self.flag_incomplete_entry,
            self.cancel_last_entry,
            self.record_payment,
            self.confirm_payment,
            self.list_incomplete_entries,
            self.reopen_entry,
            self.generate_day_summary,
        ]

    # ---- rush mode -------------------------------------------------------------

    def propose_sale(
        self,
        buyer_name: str | None = None,
        fish_name: str | None = None,
        kilograms: float | None = None,
        rate_per_kilogram: float | None = None,
        payment_mode: str | None = None,
    ) -> dict:
        """Draft a sale from what the trader said. Touches no stock and no credit.
        Speak `read_back` word for word, then wait for confirmation.

        Args:
            buyer_name: the buyer as the trader said it, e.g. "Selvi" or "Selvi akka".
            fish_name: the fish as the trader said it, local name is fine, e.g. "sankara".
            kilograms: weight sold in kilograms.
            rate_per_kilogram: price per kilogram in rupees.
            payment_mode: "credit" if the trader said kadan, credit, udhaar or baaki;
                "cash" if they said rokkam, cash or nagad. Omit if not said.
        """
        started = time.perf_counter()
        entry = SaleEntry(
            entry_id=uuid.uuid4().hex[:8],
            created_at=self._clock(),
            buyer_name=self._canonical_buyer_name(buyer_name),
            fish_name=self._canonical_fish_name(fish_name),
            kilograms=kilograms,
            rate_per_kilogram=rate_per_kilogram,
            payment_mode=_parse_payment_mode(payment_mode),
        )
        duplicate = is_duplicate(entry, self._store.list_entries())
        self._store.save_entry(entry)
        item = find_stock_item(entry.fish_name or "", self._store.list_stock())
        result = {
            "entry_id": entry.entry_id,
            "state": entry.state,
            "read_back": read_back_phrase(entry, self._language),
            "missing_fields": entry.missing_fields(),
            "possible_duplicate": duplicate,
            "needs_explicit_confirmation": needs_explicit_confirmation(entry),
            "below_base_rate": is_below_base_rate(entry, item),
            "base_rate": item.base_rate if item is not None else None,
        }
        self._log("propose_sale", entry.entry_id, result, started)
        return result

    def record_read_back(self, entry_id: str) -> dict:
        """Called by the runtime once the read-back audio has been sent. Not a model tool."""
        started = time.perf_counter()
        entry = self._require_entry(entry_id)
        entry = transition(entry, EntryState.READ_BACK, self._clock())
        self._store.save_entry(entry)
        result = {"entry_id": entry_id, "state": entry.state}
        self._log("record_read_back", entry_id, result, started)
        return result

    def confirm_sale(self, entry_id: str, explicit: bool = False) -> dict:
        """Confirm after the read-back. Commits when allowed, or routes to owner
        approval or to the incomplete queue.

        Args:
            entry_id: the entry_id returned by propose_sale.
            explicit: true only if the trader actually said sari, seri, ok, correct,
                haan or theek hai. False when confirming by silence or by moving on
                to the next sale; silence confirms cash sales only.
        """
        started = time.perf_counter()
        entry = self._require_entry(entry_id)
        try:
            outcome = self._route_confirmation(entry, explicit)
        except (InvalidTransitionError, CommitGateError) as refused:
            outcome = {
                "entry_id": entry_id,
                "state": entry.state,
                "committed": False,
                "reason": f"not confirmed: {refused}. Speak the read_back first, then confirm after the trader says yes.",
            }
        self._log("confirm_sale", entry_id, outcome, started)
        return outcome

    def correct_sale(
        self,
        entry_id: str,
        buyer_name: str | None = None,
        fish_name: str | None = None,
        kilograms: float | None = None,
        rate_per_kilogram: float | None = None,
        payment_mode: str | None = None,
    ) -> dict:
        """Apply a spoken correction ('illa, 12 kilo'). Goes back to draft and must be
        read back again before it can commit.

        Args:
            entry_id: the entry being corrected, normally the latest one.
            buyer_name: new buyer, only if the trader corrected it.
            fish_name: new fish, only if corrected.
            kilograms: new weight, only if corrected.
            rate_per_kilogram: new rate, only if corrected.
            payment_mode: "credit" or "cash", only if corrected.
        """
        started = time.perf_counter()
        entry = self._require_entry(entry_id)
        patch = {
            "buyer_name": self._canonical_buyer_name(buyer_name),
            "fish_name": self._canonical_fish_name(fish_name),
            "kilograms": kilograms,
            "rate_per_kilogram": rate_per_kilogram,
            "payment_mode": _parse_payment_mode(payment_mode),
        }
        changes = {name: value for name, value in patch.items() if value is not None}
        if entry.state != EntryState.DRAFTED:
            entry = transition(entry, EntryState.DRAFTED, self._clock())
        entry = entry.model_copy(update={**changes, "read_back_spoken_at": None, "confirmed_at": None})
        self._store.save_entry(entry)
        result = {
            "entry_id": entry_id,
            "state": entry.state,
            "read_back": read_back_phrase(entry, self._language),
            "changed": sorted(changes),
        }
        self._log("correct_sale", entry_id, result, started)
        return result

    def check_stock(self, fish_name: str) -> dict:
        """How much of a fish is left. Resolves local names and aliases.

        Args:
            fish_name: the fish as the trader said it.
        """
        started = time.perf_counter()
        item = find_stock_item(fish_name, self._store.list_stock())
        if item is None:
            result = {"found": False, "fish_name": fish_name}
        else:
            result = {
                "found": True,
                "fish_name": item.fish_name,
                "kilograms_available": item.kilograms_available,
            }
        self._log("check_stock", None, result, started)
        return result

    def check_buyer_credit(self, buyer_name: str, amount: float) -> dict:
        """Would this credit sale keep the buyer within their limit?

        Args:
            buyer_name: the buyer as the trader said it.
            amount: the sale value in rupees, kilograms times rate.
        """
        started = time.perf_counter()
        buyer = self._find_buyer(buyer_name)
        if buyer is None:
            result = {"known_buyer": False, "buyer_name": buyer_name}
        else:
            decision = decide_credit(buyer, amount)
            result = {"known_buyer": True, "buyer_name": buyer.name, **decision.model_dump()}
        self._log("check_buyer_credit", None, result, started)
        return result

    def flag_incomplete_entry(self, entry_id: str) -> dict:
        """Park an entry with missing details for follow-up mode after the rush.

        Args:
            entry_id: the entry to park.
        """
        started = time.perf_counter()
        entry = self._require_entry(entry_id)
        entry = transition(entry, EntryState.FLAGGED_INCOMPLETE, self._clock())
        self._store.save_entry(entry)
        result = {"entry_id": entry_id, "state": entry.state, "missing_fields": entry.missing_fields()}
        self._log("flag_incomplete_entry", entry_id, result, started)
        return result

    def cancel_last_entry(self) -> dict:
        """'Last entry cancel pannu.' Reverses stock and dues if already committed."""
        started = time.perf_counter()
        entry = self._store.latest_entry()
        if entry is None:
            result = {"cancelled": False, "reason": "no entries today"}
            self._log("cancel_last_entry", None, result, started)
            return result
        if entry.state == EntryState.COMMITTED:
            self._reverse_commit(entry)
        entry = transition(entry, EntryState.CANCELLED, self._clock())
        self._store.save_entry(entry)
        result = {"cancelled": True, "entry_id": entry.entry_id, "read_back": read_back_phrase(entry, self._language)}
        self._log("cancel_last_entry", entry.entry_id, result, started)
        return result

    # ---- follow-up mode --------------------------------------------------------

    def incomplete_entries(self) -> list[SaleEntry]:
        return [entry for entry in self._store.list_entries() if entry.state == EntryState.FLAGGED_INCOMPLETE]

    def list_incomplete_entries(self) -> dict:
        """Follow-up mode, after the rush: the entries parked with missing details.
        For each one, call reopen_entry, ask the trader only for the missing fields in
        one short question, then correct_sale, read back, and confirm."""
        started = time.perf_counter()
        entries = [
            {
                "entry_id": entry.entry_id,
                "read_back": read_back_phrase(entry, self._language),
                "missing_fields": entry.missing_fields(),
            }
            for entry in self.incomplete_entries()
        ]
        result = {"count": len(entries), "entries": entries}
        self._log("list_incomplete_entries", None, result, started)
        return result

    def reopen_entry(self, entry_id: str) -> dict:
        """Bring a flagged entry back to draft so follow-up mode can complete it.

        Args:
            entry_id: an entry_id from list_incomplete_entries.
        """
        started = time.perf_counter()
        entry = transition(self._require_entry(entry_id), EntryState.DRAFTED, self._clock())
        self._store.save_entry(entry)
        result = {"entry_id": entry_id, "state": entry.state, "missing_fields": entry.missing_fields()}
        self._log("reopen_entry", entry_id, result, started)
        return result

    def generate_day_summary(self) -> dict:
        """Sales, cash, credit, dues and stock left, for the end-of-rush read-out."""
        started = time.perf_counter()
        committed = [entry for entry in self._store.list_entries() if entry.state == EntryState.COMMITTED]
        cash_total = sum(entry.total_amount() or 0 for entry in committed if not entry.is_credit())
        credit_total = sum(entry.total_amount() or 0 for entry in committed if entry.is_credit())
        settled = [p for p in self._store.list_payments() if p.status == PaymentStatus.SETTLED]
        result = {
            "entries_committed": len(committed),
            "cash_total": round(cash_total, 2),
            "credit_total": round(credit_total, 2),
            "payments_received": round(sum(p.amount for p in settled), 2),
            "pending_approvals": len(self._store.list_pending_approvals()),
            "incomplete_entries": len(self.incomplete_entries()),
            "stock_left": {item.fish_name: item.kilograms_available for item in self._store.list_stock()},
            "stock": {
                item.fish_name: {
                    "opening": item.opening_kilograms,
                    "sold": item.kilograms_sold(),
                    "left": item.kilograms_available,
                    "base_rate": item.base_rate,
                }
                for item in self._store.list_stock()
            },
            "dues": {buyer.name: buyer.outstanding_dues for buyer in self._store.list_buyers()},
        }
        self._log("generate_day_summary", None, result, started)
        return result

    # ---- payments against dues -------------------------------------------------

    def record_payment(self, buyer_name: str, amount: float) -> dict:
        """The trader says a buyer paid some money against their dues. Nothing is
        written yet: speak `read_back` word for word, wait for a spoken yes, then
        call confirm_payment.

        Args:
            buyer_name: the buyer as the trader said it.
            amount: rupees received.
        """
        started = time.perf_counter()
        buyer = self._find_buyer(buyer_name)
        if buyer is None:
            result = {"known_buyer": False, "buyer_name": buyer_name}
            self._log("record_payment", None, result, started)
            return result
        payment = Payment(
            payment_id=uuid.uuid4().hex[:8],
            buyer_name=buyer.name,
            amount=float(amount),
            created_at=self._clock(),
            dues_before=buyer.outstanding_dues,
            dues_after=round(buyer.outstanding_dues - float(amount), 2),
        )
        self._store.save_payment(payment)
        result = {
            "known_buyer": True,
            "payment_id": payment.payment_id,
            "status": payment.status,
            "read_back": payment_read_back(buyer.name, payment.amount, payment.dues_after, self._language),
            "dues_before": payment.dues_before,
            "dues_after": payment.dues_after,
            "advance": payment.dues_after < 0,
        }
        self._log("record_payment", None, result, started)
        return result

    def record_payment_read_back(self, payment_id: str) -> dict:
        """Called by the runtime once the read-back audio has been sent. Not a model tool."""
        payment = self._require_payment(payment_id)
        payment = payment.model_copy(update={"read_back_spoken_at": self._clock()})
        self._store.save_payment(payment)
        return {"payment_id": payment_id, "status": payment.status}

    def confirm_payment(self, payment_id: str) -> dict:
        """Apply a payment after the trader said yes to the read-back. Refuses in code
        if the read-back was never spoken.

        Args:
            payment_id: the payment_id returned by record_payment.
        """
        started = time.perf_counter()
        payment = self._require_payment(payment_id)
        refusal = None
        if payment.status != PaymentStatus.PENDING:
            refusal = f"payment is already {payment.status}"
        elif payment.read_back_spoken_at is None:
            refusal = "the read_back was not spoken yet. Speak it, wait for yes, then confirm"
        if refusal is not None:
            result = {"payment_id": payment_id, "status": payment.status, "settled": False, "reason": refusal}
            self._log("confirm_payment", None, result, started)
            return result
        buyer = self._store.get_buyer(payment.buyer_name)
        if buyer is None:
            raise KeyError(f"unknown buyer {payment.buyer_name}")
        dues_after = round(buyer.outstanding_dues - payment.amount, 2)
        self._store.save_buyer(buyer.model_copy(update={"outstanding_dues": dues_after}))
        payment = payment.model_copy(
            update={"status": PaymentStatus.SETTLED, "settled_at": self._clock(), "dues_after": dues_after}
        )
        self._store.save_payment(payment)
        result = {"payment_id": payment_id, "status": payment.status, "settled": True, "buyer_name": buyer.name, "dues_after": dues_after}
        self._log("confirm_payment", None, result, started)
        return result

    def _require_payment(self, payment_id: str) -> Payment:
        payment = self._store.get_payment(payment_id)
        if payment is None:
            raise KeyError(f"unknown payment {payment_id}")
        return payment

    # ---- owner side ------------------------------------------------------------

    def resolve_owner_approval(self, approval_id: str, approved: bool) -> dict:
        """Owner taps approve or reject on their phone."""
        started = time.perf_counter()
        approval = self._store.get_approval(approval_id)
        if approval is None:
            raise KeyError(f"unknown approval {approval_id}")
        entry = self._require_entry(approval.entry_id)
        status = ApprovalStatus.APPROVED if approved else ApprovalStatus.REJECTED
        approval = approval.model_copy(update={"status": status, "resolved_at": self._clock()})
        self._store.save_approval(approval)
        if approved:
            entry = transition(entry, EntryState.CONFIRMED, self._clock())
            entry = self._commit(entry)
        else:
            entry = transition(entry, EntryState.CANCELLED, self._clock())
        self._store.save_entry(entry)
        result = {"approval_id": approval_id, "entry_id": entry.entry_id, "state": entry.state}
        self._log("resolve_owner_approval", entry.entry_id, result, started)
        return result

    # ---- internals -------------------------------------------------------------

    def _route_confirmation(self, entry: SaleEntry, explicit: bool) -> dict:
        if entry.state == EntryState.HELD_FOR_APPROVAL:
            return {"entry_id": entry.entry_id, "state": entry.state, "committed": False,
                    "reason": "already waiting for the owner's approval"}
        if entry.state == EntryState.COMMITTED:
            return {"entry_id": entry.entry_id, "state": entry.state, "committed": True,
                    "reason": "already committed"}
        if not entry.is_complete():
            entry = transition(entry, EntryState.FLAGGED_INCOMPLETE, self._clock())
            self._store.save_entry(entry)
            return {"entry_id": entry.entry_id, "state": entry.state, "missing_fields": entry.missing_fields()}
        if needs_explicit_confirmation(entry) and not explicit:
            return {
                "entry_id": entry.entry_id,
                "state": entry.state,
                "committed": False,
                "reason": "credit sale needs a spoken confirmation",
            }
        held = self._hold_for_owner_if_needed(entry)
        if held is not None:
            return held
        entry = transition(entry, EntryState.CONFIRMED, self._clock())
        entry = self._commit(entry)
        self._store.save_entry(entry)
        return {"entry_id": entry.entry_id, "state": entry.state, "committed": True}

    def _hold_for_owner_if_needed(self, entry: SaleEntry) -> dict | None:
        """Two things need the owner: credit that would pass the buyer's limit, and a
        rate below the fish's base price. Either or both go into one approval."""
        amount = entry.total_amount() or 0.0
        reasons: list[ApprovalReason] = []
        details: dict = {}
        buyer = self._find_buyer(entry.buyer_name or "")
        if entry.is_credit() and buyer is not None:
            decision = decide_credit(buyer, amount)
            if not decision.within_limit:
                reasons.append(ApprovalReason.CREDIT_OVER_LIMIT)
                details.update(projected_dues=decision.projected_dues, credit_limit=buyer.credit_limit,
                               over_limit_by=-decision.headroom_after)
        item = find_stock_item(entry.fish_name or "", self._store.list_stock())
        if is_below_base_rate(entry, item):
            reasons.append(ApprovalReason.BELOW_BASE_RATE)
            details.update(rate_per_kilogram=entry.rate_per_kilogram, base_rate=item.base_rate, fish_name=item.fish_name)
        if not reasons:
            return None
        entry = transition(entry, EntryState.HELD_FOR_APPROVAL, self._clock())
        approval = OwnerApproval(
            approval_id=uuid.uuid4().hex[:8],
            entry_id=entry.entry_id,
            buyer_name=buyer.name if buyer is not None else (entry.buyer_name or "unknown"),
            amount=amount,
            reasons=reasons,
            requested_at=self._clock(),
            **{k: v for k, v in details.items() if k != "over_limit_by"},
        )
        self._store.save_approval(approval)
        entry = entry.model_copy(update={"approval_id": approval.approval_id})
        self._store.save_entry(entry)
        return {
            "entry_id": entry.entry_id,
            "state": entry.state,
            "committed": False,
            "approval_id": approval.approval_id,
            "reasons": [reason.value for reason in reasons],
            **details,
        }

    def set_base_rate(self, fish_name: str, base_rate: float | None) -> dict:
        """Owner sets the minimum rate for a fish. Not a model tool."""
        started = time.perf_counter()
        item = find_stock_item(fish_name, self._store.list_stock())
        if item is None:
            raise KeyError(f"unknown fish {fish_name}")
        self._store.save_stock_item(item.model_copy(update={"base_rate": base_rate}))
        result = {"fish_name": item.fish_name, "base_rate": base_rate}
        self._log("set_base_rate", None, result, started)
        return result

    def _commit(self, entry: SaleEntry) -> SaleEntry:
        """The only path that writes stock and dues."""
        assert_commit_gate_open(entry)
        self._adjust_stock(entry, sign=-1)
        self._adjust_dues(entry, sign=+1)
        return transition(entry, EntryState.COMMITTED, self._clock())

    def _reverse_commit(self, entry: SaleEntry) -> None:
        self._adjust_stock(entry, sign=+1)
        self._adjust_dues(entry, sign=-1)

    def _adjust_stock(self, entry: SaleEntry, sign: int) -> None:
        item = find_stock_item(entry.fish_name or "", self._store.list_stock())
        if item is None:
            return
        kilograms = item.kilograms_available + sign * (entry.kilograms or 0)
        self._store.save_stock_item(item.model_copy(update={"kilograms_available": round(kilograms, 3)}))

    def _adjust_dues(self, entry: SaleEntry, sign: int) -> None:
        if not entry.is_credit():
            return
        buyer = self._find_buyer(entry.buyer_name or "")
        if buyer is None:
            return
        dues = buyer.outstanding_dues + sign * (entry.total_amount() or 0)
        self._store.save_buyer(buyer.model_copy(update={"outstanding_dues": round(dues, 2)}))

    def _find_buyer(self, spoken_name: str | None):
        return find_buyer(spoken_name or "", self._store.list_buyers())

    def _canonical_buyer_name(self, spoken_name: str | None) -> str | None:
        """Known buyers get their ledger name; unknown ones keep what was said."""
        cleaned = _clean(spoken_name)
        if cleaned is None:
            return None
        buyer = self._find_buyer(cleaned)
        return buyer.name if buyer is not None else cleaned

    def _canonical_fish_name(self, spoken_name: str | None) -> str | None:
        cleaned = _clean(spoken_name)
        if cleaned is None:
            return None
        item = find_stock_item(cleaned, self._store.list_stock())
        if item is None:
            return cleaned
        return item.fish_name

    def _require_entry(self, entry_id: str) -> SaleEntry:
        entry = self._store.get_entry(entry_id)
        if entry is None:
            raise KeyError(f"unknown entry {entry_id}")
        return entry

    def _log(self, action: str, entry_id: str | None, details: dict, started: float) -> None:
        elapsed = int((time.perf_counter() - started) * 1000)
        line = ActionLogLine(
            at=self._clock(),
            action=action,
            entry_id=entry_id,
            details=details,
            duration_milliseconds=elapsed,
        )
        self._store.log_action(line)


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return stripped


def _parse_payment_mode(value: str | None) -> PaymentMode | None:
    if value is None:
        return None
    lowered = value.strip().lower()
    credit_words = {"credit", "kadan", "udhaar", "udhar", "baaki"}
    cash_words = {"cash", "rokkam", "nagad", "paisa"}
    if lowered in credit_words:
        return PaymentMode.CREDIT
    if lowered in cash_words:
        return PaymentMode.CASH
    return None
