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


HONORIFICS = ("akka", "anna", "amma", "appa", "thatha", "bhai", "didi", "ji", "sir", "madam", "saab", "sahab")


def strip_honorifics(spoken_name: str) -> str:
    words = [w for w in spoken_name.strip().lower().replace("-", " ").split() if w not in HONORIFICS]
    return " ".join(words)


def find_buyer(spoken_name: str, buyers: list[Buyer]) -> Buyer | None:
    """'Selvi akka', 'selvi' and 'Selvi Akka' all mean the buyer named Selvi."""
    wanted = strip_honorifics(spoken_name)
    if not wanted:
        return None
    for buyer in buyers:
        if strip_honorifics(buyer.name) == wanted:
            return buyer
    for buyer in buyers:
        known = strip_honorifics(buyer.name)
        if known.startswith(wanted) or wanted.startswith(known):
            return buyer
    return None


def find_stock_item(spoken_name: str, stock: list[StockItem]) -> StockItem | None:
    for item in stock:
        if item.matches(spoken_name):
            return item
    return None


def is_below_base_rate(entry: SaleEntry, item: StockItem | None) -> bool:
    if item is None or item.base_rate is None or entry.rate_per_kilogram is None:
        return False
    return entry.rate_per_kilogram < item.base_rate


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


READ_BACK_WORDS = {
    "ta": {"to": "{buyer}-ku", "kilo": "kilo", "rate": "{rate} rate", "credit": "kadan", "cash": "rokkam",
           "total": "Total {total}", "later": "Aprom kekkaren",
           "buyer_name": "yaaru", "fish_name": "enna meen", "kilograms": "evlo kilo",
           "rate_per_kilogram": "enna rate", "payment_mode": "kadan-a rokkam-a"},
    "hi": {"to": "{buyer} ko", "kilo": "kilo", "rate": "{rate} rate", "credit": "udhaar", "cash": "nagad",
           "total": "Total {total}", "later": "Baad mein poochunga",
           "buyer_name": "kaun", "fish_name": "kaunsi machli", "kilograms": "kitna kilo",
           "rate_per_kilogram": "kya rate", "payment_mode": "udhaar ya nagad"},
    "en": {"to": "{buyer}", "kilo": "kilo", "rate": "at {rate}", "credit": "credit", "cash": "cash",
           "total": "Total {total}", "later": "Will ask later",
           "buyer_name": "buyer", "fish_name": "fish", "kilograms": "kilos",
           "rate_per_kilogram": "rate", "payment_mode": "cash or credit"},
}


def read_back_phrase(entry: SaleEntry, language: str = "ta") -> str:
    """The exact phrase the agent should speak, in the trader's language. Returned by
    the tool so the model repeats it instead of improvising numbers."""
    words = READ_BACK_WORDS.get(language, READ_BACK_WORDS["ta"])
    what_was_sold: list[str] = []
    if entry.buyer_name:
        what_was_sold.append(words["to"].format(buyer=entry.buyer_name))
    if entry.fish_name:
        what_was_sold.append(entry.fish_name)
    if entry.kilograms is not None:
        what_was_sold.append(f"{_short_number(entry.kilograms)} {words['kilo']}")
    terms: list[str] = []
    if entry.rate_per_kilogram is not None:
        terms.append(words["rate"].format(rate=_short_number(entry.rate_per_kilogram)))
    if entry.payment_mode is not None:
        terms.append(words["credit"] if entry.is_credit() else words["cash"])
    clauses = [" ".join(what_was_sold)] if what_was_sold else []
    phrase = ", ".join([*clauses, *terms])
    total = entry.total_amount()
    if total is not None:
        phrase = f"{phrase}. {words['total'].format(total=_short_number(total))}"
    missing = entry.missing_fields()
    if missing:
        questions = ", ".join(words[name] for name in missing)
        phrase = f"{phrase}. {words['later']}: {questions}"
    return phrase


PAYMENT_WORDS = {
    "ta": "{buyer} {amount} kuduthanga. Baaki {balance}",
    "hi": "{buyer} ne {amount} diya. Baaki {balance}",
    "en": "{buyer} paid {amount}. Balance {balance}",
}


def payment_read_back(buyer_name: str, amount: float, balance_after: float, language: str = "ta") -> str:
    template = PAYMENT_WORDS.get(language, PAYMENT_WORDS["ta"])
    return template.format(buyer=buyer_name, amount=_short_number(amount), balance=_short_number(balance_after))


def _short_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"
