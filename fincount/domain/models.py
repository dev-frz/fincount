"""Domain models. Plain data with a few domain helpers, no persistence logic."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class PaymentMode(StrEnum):
    CASH = "cash"
    CREDIT = "credit"


class EntryState(StrEnum):
    DRAFTED = "drafted"
    READ_BACK = "read_back"
    CONFIRMED = "confirmed"
    HELD_FOR_APPROVAL = "held_for_approval"
    FLAGGED_INCOMPLETE = "flagged_incomplete"
    COMMITTED = "committed"
    CANCELLED = "cancelled"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


REQUIRED_SALE_FIELDS = (
    "buyer_name",
    "fish_name",
    "kilograms",
    "rate_per_kilogram",
    "payment_mode",
)


class SaleEntry(BaseModel):
    entry_id: str
    created_at: datetime
    buyer_name: str | None = None
    fish_name: str | None = None
    kilograms: float | None = None
    rate_per_kilogram: float | None = None
    payment_mode: PaymentMode | None = None
    state: EntryState = EntryState.DRAFTED
    read_back_spoken_at: datetime | None = None
    confirmed_at: datetime | None = None
    committed_at: datetime | None = None
    approval_id: str | None = None

    def total_amount(self) -> float | None:
        if self.kilograms is None or self.rate_per_kilogram is None:
            return None
        return round(self.kilograms * self.rate_per_kilogram, 2)

    def missing_fields(self) -> list[str]:
        return [name for name in REQUIRED_SALE_FIELDS if getattr(self, name) is None]

    def is_complete(self) -> bool:
        return not self.missing_fields()

    def is_credit(self) -> bool:
        return self.payment_mode == PaymentMode.CREDIT


class Buyer(BaseModel):
    name: str
    credit_limit: float
    outstanding_dues: float = 0.0

    def headroom(self) -> float:
        return round(self.credit_limit - self.outstanding_dues, 2)


class StockItem(BaseModel):
    fish_name: str
    kilograms_available: float
    opening_kilograms: float | None = None  # what the stall started the morning with
    base_rate: float | None = None  # minimum rupees per kilogram the owner allows without approval
    aliases: list[str] = Field(default_factory=list)

    def kilograms_sold(self) -> float | None:
        if self.opening_kilograms is None:
            return None
        return round(self.opening_kilograms - self.kilograms_available, 3)

    def matches(self, spoken_name: str) -> bool:
        wanted = spoken_name.strip().lower()
        candidates = [self.fish_name.lower(), *(alias.lower() for alias in self.aliases)]
        return wanted in candidates


class ApprovalReason(StrEnum):
    CREDIT_OVER_LIMIT = "credit_over_limit"
    BELOW_BASE_RATE = "below_base_rate"


class OwnerApproval(BaseModel):
    approval_id: str
    entry_id: str
    buyer_name: str
    amount: float
    reasons: list[ApprovalReason] = Field(default_factory=list)
    projected_dues: float | None = None
    credit_limit: float | None = None
    rate_per_kilogram: float | None = None
    base_rate: float | None = None
    fish_name: str | None = None
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_at: datetime
    resolved_at: datetime | None = None


class PaymentStatus(StrEnum):
    PENDING = "pending"
    SETTLED = "settled"
    CANCELLED = "cancelled"


class Payment(BaseModel):
    """Money received against a buyer's dues. Settled only after a spoken read-back
    and a spoken yes, like a sale: it is a credit write."""

    payment_id: str
    buyer_name: str
    amount: float
    created_at: datetime
    status: PaymentStatus = PaymentStatus.PENDING
    read_back_spoken_at: datetime | None = None
    settled_at: datetime | None = None
    dues_before: float | None = None
    dues_after: float | None = None


class ActionLogLine(BaseModel):
    at: datetime
    action: str
    entry_id: str | None = None
    details: dict = Field(default_factory=dict)
    duration_milliseconds: int | None = None
