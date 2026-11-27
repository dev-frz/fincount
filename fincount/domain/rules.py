"""Pure business rules. No I/O, no clock, no store: every function is a unit test away."""

from datetime import timedelta

from pydantic import BaseModel

from fincount.domain.models import Buyer, PaymentMode, SaleEntry, StockItem

DUPLICATE_WINDOW = timedelta(minutes=2)


class CreditDecision(BaseModel):
    within_limit: bool
    projected_dues: float
    headroom_after: float


def decide_credit(buyer: Buyer, amount: float) -> CreditDecision:
    projected_dues = round(buyer.outstanding_dues + amount, 2)
    headroom_after = round(buyer.credit_limit - projected_dues, 2)
    return CreditDecision(
        within_limit=headroom_after >= 0,
        projected_dues=projected_dues,
        headroom_after=headroom_after,
    )


def find_stock_item(spoken_name: str, stock: list[StockItem]) -> StockItem | None:
    for item in stock:
        if item.matches(spoken_name):
            return item
    return None


def is_duplicate(candidate: SaleEntry, recent_entries: list[SaleEntry]) -> bool:
    return any(_same_sale(candidate, earlier) for earlier in recent_entries)


def _same_sale(candidate: SaleEntry, earlier: SaleEntry) -> bool:
    if earlier.entry_id == candidate.entry_id:
        return False
    if abs(candidate.created_at - earlier.created_at) > DUPLICATE_WINDOW:
        return False
    same_fields = (
        candidate.buyer_name,
        candidate.fish_name,
        candidate.kilograms,
        candidate.rate_per_kilogram,
    ) == (
        earlier.buyer_name,
        earlier.fish_name,
        earlier.kilograms,
        earlier.rate_per_kilogram,
    )
    return same_fields and earlier.state.value != "cancelled"


def needs_explicit_confirmation(entry: SaleEntry) -> bool:
    """Cash sales may confirm by silence; credit sales need a spoken 'sari'."""
    return entry.payment_mode == PaymentMode.CREDIT


def read_back_phrase(entry: SaleEntry) -> str:
    """The exact Tanglish phrase the agent should speak. Returned by the tool so the
    model repeats it instead of improvising numbers."""
    what_was_sold: list[str] = []
    if entry.buyer_name:
        what_was_sold.append(f"{entry.buyer_name}-ku")
    if entry.fish_name:
        what_was_sold.append(entry.fish_name)
    if entry.kilograms is not None:
        what_was_sold.append(f"{_short_number(entry.kilograms)} kilo")
    terms: list[str] = []
    if entry.rate_per_kilogram is not None:
        terms.append(f"{_short_number(entry.rate_per_kilogram)} rate")
    if entry.payment_mode is not None:
        terms.append("kadan" if entry.is_credit() else "rokkam")
    clauses = [" ".join(what_was_sold)] if what_was_sold else []
    phrase = ", ".join([*clauses, *terms])
    total = entry.total_amount()
    if total is not None:
        phrase = f"{phrase}. Total {_short_number(total)}"
    missing = entry.missing_fields()
    if missing:
        phrase = f"{phrase}. {_missing_phrase(missing)}"
    return phrase


def _missing_phrase(missing: list[str]) -> str:
    labels = {
        "buyer_name": "yaaru",
        "fish_name": "enna meen",
        "kilograms": "evlo kilo",
        "rate_per_kilogram": "enna rate",
        "payment_mode": "kadan-a rokkam-a",
    }
    questions = ", ".join(labels[name] for name in missing)
    return f"Aprom kekkaren: {questions}"


def _short_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"
