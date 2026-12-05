"""Scores what the agent extracted against what was actually said."""

from pydantic import BaseModel

FIELDS = ("buyer_name", "fish_name", "kilograms", "rate_per_kilogram", "payment_mode")


class ExpectedEntry(BaseModel):
    file: str
    buyer_name: str
    fish_name: str
    kilograms: float
    rate_per_kilogram: float
    payment_mode: str


def compare_fields(expected: ExpectedEntry, got: dict | None) -> dict[str, bool]:
    if got is None:
        return {field: False for field in FIELDS}
    return {
        "buyer_name": _name_matches(expected.buyer_name, got.get("buyer_name")),
        "fish_name": _name_matches(expected.fish_name, got.get("fish_name")),
        "kilograms": _number_matches(expected.kilograms, got.get("kilograms")),
        "rate_per_kilogram": _number_matches(expected.rate_per_kilogram, got.get("rate_per_kilogram")),
        "payment_mode": _mode_matches(expected.payment_mode, got.get("payment_mode")),
    }


def percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = round((len(ordered) - 1) * fraction)
    return ordered[index]


def _name_matches(expected: str, got: str | None) -> bool:
    if not got:
        return False
    wanted, heard = expected.strip().lower(), got.strip().lower()
    return wanted in heard or heard in wanted


def _number_matches(expected: float, got) -> bool:
    try:
        return abs(float(got) - float(expected)) < 1e-6
    except (TypeError, ValueError):
        return False


def _mode_matches(expected: str, got: str | None) -> bool:
    credit = {"credit", "kadan", "udhaar", "baaki"}
    cash = {"cash", "rokkam", "nagad"}
    wanted = (expected or "").strip().lower()
    heard = (got or "").strip().lower()
    return (wanted in credit and heard in credit) or (wanted in cash and heard in cash)
