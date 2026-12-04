"""Store contract plus an in-memory implementation shaped like the Firestore one.

Collections: buyers, stock, entries, approvals, action_log.
Swap `InMemoryStore` for a Firestore-backed class with the same methods on Cloud Run."""

from datetime import datetime
from typing import Protocol

from fincount.domain.models import ActionLogLine, Buyer, OwnerApproval, SaleEntry, StockItem


class SalesStore(Protocol):
    def get_buyer(self, name: str) -> Buyer | None: ...
    def save_buyer(self, buyer: Buyer) -> None: ...
    def list_stock(self) -> list[StockItem]: ...
    def save_stock_item(self, item: StockItem) -> None: ...
    def get_entry(self, entry_id: str) -> SaleEntry | None: ...
    def save_entry(self, entry: SaleEntry) -> None: ...
    def list_entries(self) -> list[SaleEntry]: ...
    def latest_entry(self) -> SaleEntry | None: ...
    def get_approval(self, approval_id: str) -> OwnerApproval | None: ...
    def save_approval(self, approval: OwnerApproval) -> None: ...
    def list_pending_approvals(self) -> list[OwnerApproval]: ...
    def log_action(self, line: ActionLogLine) -> None: ...
    def list_actions(self) -> list[ActionLogLine]: ...


class InMemoryStore:
    def __init__(self) -> None:
        self._buyers: dict[str, Buyer] = {}
        self._stock: dict[str, StockItem] = {}
        self._entries: dict[str, SaleEntry] = {}
        self._approvals: dict[str, OwnerApproval] = {}
        self._actions: list[ActionLogLine] = []

    def get_buyer(self, name: str) -> Buyer | None:
        return self._buyers.get(_key(name))

    def save_buyer(self, buyer: Buyer) -> None:
        self._buyers[_key(buyer.name)] = buyer

    def list_stock(self) -> list[StockItem]:
        return list(self._stock.values())

    def save_stock_item(self, item: StockItem) -> None:
        self._stock[_key(item.fish_name)] = item

    def get_entry(self, entry_id: str) -> SaleEntry | None:
        return self._entries.get(entry_id)

    def save_entry(self, entry: SaleEntry) -> None:
        self._entries[entry.entry_id] = entry

    def list_entries(self) -> list[SaleEntry]:
        return sorted(self._entries.values(), key=_created_at)

    def latest_entry(self) -> SaleEntry | None:
        entries = self.list_entries()
        if not entries:
            return None
        return entries[-1]

    def get_approval(self, approval_id: str) -> OwnerApproval | None:
        return self._approvals.get(approval_id)

    def save_approval(self, approval: OwnerApproval) -> None:
        self._approvals[approval.approval_id] = approval

    def list_pending_approvals(self) -> list[OwnerApproval]:
        return [approval for approval in self._approvals.values() if approval.status == "pending"]

    def log_action(self, line: ActionLogLine) -> None:
        self._actions.append(line)

    def list_actions(self) -> list[ActionLogLine]:
        return list(self._actions)


def _key(name: str) -> str:
    return name.strip().lower()


def _created_at(entry: SaleEntry) -> datetime:
    return entry.created_at
