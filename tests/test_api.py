import pytest
from fastapi.testclient import TestClient

from fincount.api import app as api


@pytest.fixture
def client():
    api.reset_state()
    return TestClient(api.app)


def held_credit_sale() -> dict:
    proposed = api.state.tools.propose_sale(
        buyer_name="Kumar", fish_name="sankara", kilograms=2, rate_per_kilogram=380, payment_mode="credit"
    )
    api.state.tools.record_read_back(proposed["entry_id"])
    return api.state.tools.confirm_sale(proposed["entry_id"], explicit=True)


def test_pages_and_health(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert "hold to talk" in client.get("/").text
    assert "needs your approval" in client.get("/owner").text


def test_entries_and_summary_start_empty(client):
    assert client.get("/api/entries").json() == []
    summary = client.get("/api/summary").json()
    assert summary["entries_committed"] == 0
    assert summary["stock_left"]["sankara"] == 100


def test_owner_approves_a_held_sale(client):
    held = held_credit_sale()
    pending = client.get("/api/approvals").json()
    assert [approval["approval_id"] for approval in pending] == [held["approval_id"]]

    response = client.post(f"/api/approvals/{held['approval_id']}", json={"approved": True})
    assert response.status_code == 200
    assert response.json()["state"] == "committed"
    assert client.get("/api/approvals").json() == []
    assert client.get("/api/summary").json()["stock_left"]["sankara"] == 98


def test_unknown_approval_is_404(client):
    assert client.post("/api/approvals/nope", json={"approved": True}).status_code == 404


def test_entries_include_total_and_missing_fields(client):
    api.state.tools.propose_sale(buyer_name="Selvi", fish_name="sankara", kilograms=10)
    [entry] = client.get("/api/entries").json()
    assert entry["total_amount"] is None
    assert entry["missing_fields"] == ["rate_per_kilogram", "payment_mode"]


def test_reset_clears_entries(client):
    held_credit_sale()
    client.post("/api/reset")
    assert client.get("/api/entries").json() == []
    assert client.get("/api/actions").json() == []
