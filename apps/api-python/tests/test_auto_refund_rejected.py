"""Automatic refund for a purchase the supplier provably never accepted.

Incident 2026-11-21: ISQUAREDATA rejected a N1,673 data order (HTTP 400) and later
said it had no record of it. The customer's wallet stayed debited with the purchase
"pending" for 8 hours, because the sweep only ever acted on confirmed success.

A refund cannot be undone, so it fires ONLY when every safeguard holds: the supplier
rejected the order (our own recorded note), now says it has NO RECORD of the reference
(its own 404 body, not a network failure), no supplier reference exists, it is at
least 30 minutes old and it is still pending at the instant of the refund.
"""
import secrets
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.database import db_session, q
from app.provider_base import StatusResult
from app.provider_isquaredata import IsquareDataAdapter

REJECTED = ("MTN 5GB MONTHLY data purchase for 08137274375 | Category: Monthly Plans | Price: 1673.00 "
            "| Pending ISQUAREDATA confirmation | ISQUAREDATA rejected the purchase (HTTP 400)")
PLAIN_PENDING = "MTN 1GB WEEKLY data purchase for 08012345678 | Pending ISQUAREDATA confirmation"


@pytest.fixture(autouse=True)
def _arm(monkeypatch):
    monkeypatch.setattr(settings, "isquaredata_username", "test-user")
    monkeypatch.setattr(settings, "isquaredata_password", "test-pass")
    monkeypatch.setattr(main, "_auto_requery_last_ran", 0.0)
    monkeypatch.setattr(main, "_auto_requery_running", False)
    yield
    with db_session() as db:
        q(db, "DELETE FROM transactions WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'autorefund-%@example.com')")
        q(db, "DELETE FROM users WHERE email LIKE 'autorefund-%@example.com'")


def _status(monkeypatch, **fields):
    async def fake(self, reference):
        return StatusResult(**fields)
    monkeypatch.setattr(IsquareDataAdapter, "transaction_status", fake)


def _tx(*, description=REJECTED, age_minutes=45, provider_reference=None, amount=1673, start_balance=237.5):
    suffix = secrets.token_hex(4)
    with TestClient(main.app) as client:
        user_id = client.post("/api/register", json={
            "name": "Refund User", "email": f"autorefund-{suffix}@example.com",
            "phone": f"080{int(suffix, 16) % 10**8:08d}", "password": "password123"}).json()["user"]["id"]
    reference = f"arref{secrets.token_hex(6)}"
    created = (datetime.now() - timedelta(minutes=age_minutes)).strftime("%Y-%m-%d %H:%M:%S.%f")
    with db_session() as db:
        q(db, "UPDATE users SET balance=:b WHERE id=:id", {"b": start_balance, "id": user_id})
        q(db, "INSERT INTO transactions(user_id, type, amount, status, reference, provider_reference, description, provider, created_at) "
              "VALUES(:u, 'debit', :a, 'pending', :r, :pr, :d, 'isquaredata', :c)",
          {"u": user_id, "a": amount, "r": reference, "pr": provider_reference, "d": description, "c": created})
    return user_id, reference


def _sweep():
    with TestClient(main.app) as client:
        assert client.get("/api/status").status_code == 200


def _state(user_id, reference):
    with db_session() as db:
        row = q(db, "SELECT status, description FROM transactions WHERE reference=:r", {"r": reference}).mappings().first()
        balance = float(q(db, "SELECT balance FROM users WHERE id=:id", {"id": user_id}).scalar())
    return row["status"], row["description"], balance


# ------------------------------------------------------------ the refund happens
def test_a_rejected_order_the_supplier_has_no_record_of_is_refunded(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx()
    _sweep()
    status, description, balance = _state(user_id, ref)
    assert status == "failed"
    assert balance == 237.5 + 1673
    assert "Refunded automatically" in description and "no record" in description


def test_the_refund_is_paid_exactly_once_however_often_the_sweep_runs(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx()
    for _ in range(3):
        monkeypatch.setattr(main, "_auto_requery_last_ran", 0.0)
        _sweep()
    assert _state(user_id, ref)[2] == 237.5 + 1673


def test_a_4xx_other_than_400_that_the_app_recorded_as_rejected_also_counts(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx(description=REJECTED.replace("HTTP 400", "HTTP 422"))
    _sweep()
    assert _state(user_id, ref)[0] == "failed"


# --------------------------------------------------- every reason it must refuse
def test_no_refund_when_the_supplier_is_simply_unreachable(monkeypatch):
    """A timeout or 5xx on the status check is NOT 'no record'."""
    _status(monkeypatch, recognized=False, not_found=False, message="status request failed")
    user_id, ref = _tx()
    _sweep()
    status, _, balance = _state(user_id, ref)
    assert status == "pending" and balance == 237.5


def test_no_refund_when_the_order_was_never_recorded_as_rejected(monkeypatch):
    """Unknown outcome (e.g. a timeout at submit): the order may still be processing."""
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx(description=PLAIN_PENDING)
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


def test_no_refund_when_a_server_error_was_recorded_instead_of_a_rejection(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx(description=PLAIN_PENDING + " | ISQUAREDATA returned HTTP 503")
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


def test_no_refund_before_the_thirty_minute_safety_margin(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx(age_minutes=20)      # past the 10 min requery, short of the 30 min refund
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


def test_no_refund_when_the_supplier_gave_us_a_reference(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx(provider_reference="SUP123")
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


def test_a_delivery_confirmed_by_the_supplier_is_finalized_not_refunded(monkeypatch):
    _status(monkeypatch, recognized=True, status="successful")
    user_id, ref = _tx()
    _sweep()
    status, _, balance = _state(user_id, ref)
    assert status == "successful" and balance == 237.5


def test_a_supplier_still_processing_it_is_left_alone(monkeypatch):
    _status(monkeypatch, recognized=True, status="pending")
    user_id, ref = _tx()
    _sweep()
    assert _state(user_id, ref) [0] == "pending"


def test_a_failed_status_alone_still_never_refunds(monkeypatch):
    """The webhook's double-confirmed path owns failures; the sweep stays out of it."""
    _status(monkeypatch, recognized=True, status="failed")
    user_id, ref = _tx()
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


def test_a_row_that_already_changed_is_never_refunded_again(monkeypatch):
    """An admin or webhook got there first: the guarded UPDATE matches nothing."""
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx()
    with db_session() as db:
        q(db, "UPDATE transactions SET status='failed' WHERE reference=:r", {"r": ref})
    _sweep()
    assert _state(user_id, ref)[2] == 237.5


def test_other_providers_and_credit_rows_are_never_touched(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    user_id, ref = _tx()
    with db_session() as db:
        q(db, "UPDATE transactions SET provider='wisesub' WHERE reference=:r", {"r": ref})
    _sweep()
    assert _state(user_id, ref)[0] == "pending"


# ----------------------------------------------- the adapter's "no record" signal
class _Resp:
    def __init__(self, status, body=None, raises=False):
        self.status_code, self._body, self._raises = status, body, raises

    def json(self):
        if self._raises:
            raise ValueError("not json")
        return self._body


def _adapter_with(monkeypatch, response=None, error=None):
    class _Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, headers=None):
            if error:
                raise error
            return response
    monkeypatch.setattr("app.provider_isquaredata.httpx.AsyncClient", _Client)
    return IsquareDataAdapter()


@pytest.mark.asyncio
async def test_the_suppliers_own_not_found_sets_the_signal(monkeypatch):
    result = await _adapter_with(monkeypatch, _Resp(404, {"detail": "Not found."})).transaction_status("abc123def456")
    assert result.not_found is True and result.recognized is False


@pytest.mark.asyncio
@pytest.mark.parametrize("response", [
    _Resp(404, {"detail": "Something else"}),
    _Resp(404, None, raises=True),
    _Resp(404, ["Not found."]),
    _Resp(500, {"detail": "Not found."}),
    _Resp(502, {"detail": "Not found."}),
    _Resp(401, {"detail": "Not found."}),
    _Resp(429, {"detail": "Not found."}),
])
async def test_anything_else_never_sets_the_signal(monkeypatch, response):
    result = await _adapter_with(monkeypatch, response).transaction_status("abc123def456")
    assert result.not_found is False


@pytest.mark.asyncio
async def test_a_network_failure_never_sets_the_signal(monkeypatch):
    result = await _adapter_with(monkeypatch, error=httpx.ConnectTimeout("slow")).transaction_status("abc123def456")
    assert result.not_found is False and result.recognized is False


def test_the_signal_defaults_to_false_so_other_providers_never_trigger_it():
    assert StatusResult(recognized=False).not_found is False


# ----------------- the SQL guards, exercised directly (the last line of defence)
# The checks above all stop at the early returns. These call the refund routine with a
# STALE copy of the row, exactly what a race looks like: the sweep read the row as
# pending, then a webhook / admin / another sweep changed it before the UPDATE ran.
def _stale_snapshot(reference):
    with db_session() as db:
        return dict(q(db, "SELECT id, user_id, amount, reference, provider_reference, description, created_at "
                          "FROM transactions WHERE reference=:r", {"r": reference}).mappings().first())


def _refund_now(snapshot):
    import asyncio
    outcome = StatusResult(recognized=False, not_found=True)
    cutoff = datetime.now() - timedelta(minutes=30)
    asyncio.run(main._refund_rejected_unrecorded_purchase(snapshot, outcome, cutoff))


def test_a_race_that_already_resolved_the_row_cannot_be_refunded_twice():
    user_id, ref = _tx()
    snapshot = _stale_snapshot(ref)                       # sweep saw it as pending...
    with db_session() as db:                              # ...then an admin refunded it first
        q(db, "UPDATE transactions SET status='failed' WHERE reference=:r", {"r": ref})
    _refund_now(snapshot)
    assert _state(user_id, ref)[2] == 237.5               # no second credit


def test_a_race_that_finalized_the_row_cannot_be_refunded():
    user_id, ref = _tx()
    snapshot = _stale_snapshot(ref)
    with db_session() as db:                              # the webhook confirmed delivery meanwhile
        q(db, "UPDATE transactions SET status='successful' WHERE reference=:r", {"r": ref})
    _refund_now(snapshot)
    status, _, balance = _state(user_id, ref)
    assert status == "successful" and balance == 237.5


def test_a_race_that_stored_a_supplier_reference_cannot_be_refunded():
    user_id, ref = _tx()
    snapshot = _stale_snapshot(ref)
    with db_session() as db:                              # the supplier's reference arrived meanwhile
        q(db, "UPDATE transactions SET provider_reference='SUP-LATE' WHERE reference=:r", {"r": ref})
    _refund_now(snapshot)
    assert _state(user_id, ref)[0] == "pending" and _state(user_id, ref)[2] == 237.5


def test_a_row_belonging_to_another_supplier_is_never_refunded_by_this_routine():
    user_id, ref = _tx()
    snapshot = _stale_snapshot(ref)
    with db_session() as db:
        q(db, "UPDATE transactions SET provider='wisesub' WHERE reference=:r", {"r": ref})
    _refund_now(snapshot)
    assert _state(user_id, ref)[0] == "pending" and _state(user_id, ref)[2] == 237.5


def test_a_wallet_funding_row_is_never_treated_as_a_purchase():
    user_id, ref = _tx()
    snapshot = _stale_snapshot(ref)
    with db_session() as db:
        q(db, "UPDATE transactions SET type='wallet_funding' WHERE reference=:r", {"r": ref})
    _refund_now(snapshot)
    assert _state(user_id, ref)[2] == 237.5
