from datetime import datetime, timedelta, timezone

from fincount.domain.models import Buyer, PaymentMode, SaleEntry, StockItem
from fincount.domain.rules import (
    find_buyer,
    decide_credit,
    find_stock_item,
    is_duplicate,
    needs_explicit_confirmation,
    read_back_phrase,
)

AT = datetime(2026, 12, 1, 5, 30, tzinfo=timezone.utc)


def entry(**overrides) -> SaleEntry:
    fields = {
        "entry_id": "e1",
        "created_at": AT,
        "buyer_name": "Selvi",
        "fish_name": "sankara",
        "kilograms": 10,
        "rate_per_kilogram": 380,
        "payment_mode": PaymentMode.CREDIT,
    }
    fields.update(overrides)
    return SaleEntry(**fields)


def test_credit_within_limit():
    decision = decide_credit(Buyer(name="Selvi", credit_limit=5000, outstanding_dues=1500), 3000)
    assert decision.within_limit
    assert decision.projected_dues == 4500
    assert decision.headroom_after == 500


def test_credit_over_limit_is_flagged():
    decision = decide_credit(Buyer(name="Kumar", credit_limit=2000, outstanding_dues=1900), 500)
    assert not decision.within_limit
    assert decision.headroom_after == -400


def test_fish_alias_resolves_to_stock_item():
    stock = [StockItem(fish_name="sankara", kilograms_available=10, aliases=["red snapper"])]
    assert find_stock_item("Red Snapper", stock).fish_name == "sankara"
    assert find_stock_item("vaaval", stock) is None


def test_duplicate_within_two_minutes():
    earlier = entry(entry_id="e0", created_at=AT - timedelta(seconds=90))
    assert is_duplicate(entry(), [earlier])


def test_not_duplicate_after_window_or_when_cancelled():
    old = entry(entry_id="e0", created_at=AT - timedelta(minutes=5))
    cancelled = entry(entry_id="e2", state="cancelled")
    assert not is_duplicate(entry(), [old, cancelled])


def test_credit_needs_explicit_confirmation_cash_does_not():
    assert needs_explicit_confirmation(entry())
    assert not needs_explicit_confirmation(entry(payment_mode=PaymentMode.CASH))


def test_read_back_phrase_complete_entry():
    assert read_back_phrase(entry()) == "Selvi-ku sankara 10 kilo, 380 rate, kadan. Total 3800"


def test_read_back_phrase_names_missing_fields():
    phrase = read_back_phrase(entry(rate_per_kilogram=None, payment_mode=None))
    assert phrase == "Selvi-ku sankara 10 kilo. Aprom kekkaren: enna rate, kadan-a rokkam-a"


def test_read_back_phrase_in_hindi_and_english():
    hindi = read_back_phrase(entry(), "hi")
    assert hindi == "Selvi ko sankara 10 kilo, 380 rate, udhaar. Total 3800"
    english = read_back_phrase(entry(payment_mode=PaymentMode.CASH, rate_per_kilogram=None), "en")
    assert english == "Selvi sankara 10 kilo, cash. Will ask later: rate"


def test_unknown_language_falls_back_to_tamil():
    assert read_back_phrase(entry(), "fr") == read_back_phrase(entry(), "ta")


def test_spoken_buyer_names_resolve_with_honorifics_and_case():
    buyers = [Buyer(name="Selvi", credit_limit=1, outstanding_dues=0), Buyer(name="Kumar", credit_limit=1, outstanding_dues=0)]
    assert find_buyer("Selvi akka", buyers).name == "Selvi"
    assert find_buyer("kumar anna", buyers).name == "Kumar"
    assert find_buyer("Kumar Anna-ku", buyers).name == "Kumar"
    assert find_buyer("Ramesh anna", buyers) is None
    assert find_buyer("akka", buyers) is None
