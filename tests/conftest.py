from datetime import datetime, timedelta, timezone

import pytest

from fincount.domain.models import Buyer, StockItem
from fincount.domain.store import InMemoryStore
from fincount.tools.sales_tools import SalesTools


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 5, 30, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store() -> InMemoryStore:
    seeded = InMemoryStore()
    seeded.save_buyer(Buyer(name="Selvi", credit_limit=5000, outstanding_dues=1000))
    seeded.save_buyer(Buyer(name="Kumar", credit_limit=2000, outstanding_dues=1900))
    seeded.save_stock_item(StockItem(fish_name="sankara", kilograms_available=100, opening_kilograms=100, base_rate=350, aliases=["red snapper", "sangara"]))
    seeded.save_stock_item(StockItem(fish_name="vanjaram", kilograms_available=40, opening_kilograms=40, base_rate=600, aliases=["seer fish"]))
    return seeded


@pytest.fixture
def tools(store: InMemoryStore, clock: FakeClock) -> SalesTools:
    return SalesTools(store, clock)


@pytest.fixture
def selvi_credit_sale() -> dict:
    return {
        "buyer_name": "Selvi",
        "fish_name": "sankara",
        "kilograms": 10,
        "rate_per_kilogram": 380,
        "payment_mode": "kadan",
    }
