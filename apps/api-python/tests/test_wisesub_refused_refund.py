"""Auto-refund for WiseSub orders WiseSub provably refused before charging.

Incident 2026-12-15..25: five WiseSub orders answered HTTP 400 (wallet too low)
and sat pending until the owner refunded each by hand. The guard refunds ONLY a
refusal whose code is on the published "refused before charge" list, and never
anything ambiguous (gateway fault, 5xx, timeout, no code) or anything WiseSub
says it knows about (successful or pending).
"""
import secrets
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import settings
from app.database import db_session, q
from app.provider_base import StatusResult
from app.provider_wisesub import WiseSubAdapter

BALANCE = 109.0
AMOUNT = 1473


@pytest.fixture(autouse=True)
def _arm_wisesub(monkeypatch):
    monkeypatch.setattr(settings, "wisesub_api_key", "test-key")
    monkeypatch.setattr(settings, "wisesub_api_secret", "test-secret")
    monkeypatch.setattr(WiseSubAdapter, "is_configured", lambda self: True)
    monkeypatch.setattr(main, "_wise_sweep_last_ran", 0.0)
    monkeypatch.setattr(main, "_wise_sweep_running", False)
    yield
    with db_session() as db:
        q(db, "DELETE FROM transactions WHERE user_id IN (SELECT id FROM users WHERE email LIKE 'wsref-%@example.com')")
        q(db, "DELETE FROM users WHERE email LIKE 'wsref-%@example.com'")


def _status(monkeypatch, *, recognized, status=None, calls=None):
    async def fake(self, reference):
        if calls is not None:
            calls.append(reference)
        return StatusResult(recognized=recognized, status=status)
    monkeypatch.setattr(WiseSubAdapter, "transaction_status", fake)


def _order(*, note=" [wisesub_code=INSUFFICIENT_FUNDS]", minutes=45, provider_reference=None,
           provider="wisesub", status="pending"):
    suffix = secrets.token_hex(4)
    with TestClient(main.app) as client:
        user_id = client.post("/api/register", json={
            "name": "Refund User", "email": f"wsref-{suffix}@example.com",
            "phone": f"080{int(suffix, 16) % 10**8:08d}", "password": "password123"}).json()["user"]["id"]
    reference = f"wsref{secrets.token_hex(6)}"
    created = (datetime.now() - timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M:%S.%f")
    with db_session() as db:
        q(db, "UPDATE users SET balance=:b WHERE id=:id", {"b": BALANCE, "id": user_id})
        q(db, "INSERT INTO transactions(user_id,type,amount,status,reference,description,provider,provider_reference,created_at) "
              "VALUES(:uid,'debit',:amt,:st,:ref,:desc,:prov,:pref,:created)",
          {"uid": user_id, "amt": AMOUNT, "st": status, "ref": reference, "prov": provider, "pref": provider_reference,
           "desc": "MTN 3.5GB Weekly data purchase for 09132252246 | Pending WiseSub confirmation | "
                   f"WiseSub returned HTTP 400 without a confirmed final outcome{note}",
           "created": created})
    return user_id, reference


def _state(user_id, reference):
    with db_session() as db:
        tx = q(db, "SELECT status, description FROM transactions WHERE reference=:r", {"r": reference}).mappings().first()
        balance = q(db, "SELECT balance FROM users WHERE id=:id", {"id": user_id}).scalar()
    return tx["status"], tx["description"], float(balance)


def _sweep():
    with TestClient(main.app) as client:
        assert client.get("/api/status").status_code == 200


def test_refund_for_insufficient_funds_returns_exact_amount_once(monkeypatch):
    _status(monkeypatch, recognized=False)
    user_id, reference = _order()
    _sweep()
    status, description, balance = _state(user_id, reference)
    assert status == "failed" and balance == BALANCE + AMOUNT
    assert "Refunded automatically" in description and "INSUFFICIENT_FUNDS" in description
    monkeypatch.setattr(main, "_wise_sweep_last_ran", 0.0)
    _sweep()  # running again must never pay twice
    assert _state(user_id, reference)[2] == BALANCE + AMOUNT


@pytest.mark.parametrize("code", sorted(main.WISESUB_REFUSED_BEFORE_CHARGE))
def test_every_listed_refusal_code_is_refunded(monkeypatch, code):
    _status(monkeypatch, recognized=False)
    user_id, reference = _order(note=f" [wisesub_code={code}]")
    _sweep()
    assert _state(user_id, reference)[0] == "failed"


@pytest.mark.parametrize("note", [
    " [wisesub_code=GATEWAY_ERROR]",     # may have been charged
    " [wisesub_code=INTERNAL_ERROR]",    # 5xx style, unknown
    " [wisesub_code=DUPLICATE_REFERENCE]",  # an earlier order exists
    " [wisesub_code=UNAUTHORIZED]",
    " [wisesub_code=SOMETHING_NEW]",
    "",                                   # no code recorded (all pre-fix orders)
])
def test_ambiguous_or_missing_code_is_never_refunded(monkeypatch, note):
    _status(monkeypatch, recognized=False)
    user_id, reference = _order(note=note)
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "pending" and balance == BALANCE


@pytest.mark.parametrize("known", ["successful", "pending"])
def test_order_wisesub_knows_is_never_refunded(monkeypatch, known):
    _status(monkeypatch, recognized=True, status=known)
    user_id, reference = _order()
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "pending" and balance == BALANCE


def test_failed_status_lookup_does_not_block_a_clear_refusal(monkeypatch):
    _status(monkeypatch, recognized=True, status="failed")
    user_id, reference = _order()
    _sweep()
    assert _state(user_id, reference)[0] == "failed"


def test_status_lookup_error_keeps_order_held(monkeypatch):
    async def boom(self, reference):
        raise RuntimeError("network down")
    monkeypatch.setattr(WiseSubAdapter, "transaction_status", boom)
    user_id, reference = _order()
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "pending" and balance == BALANCE


def test_young_order_is_left_alone(monkeypatch):
    calls = []
    _status(monkeypatch, recognized=False, calls=calls)
    user_id, reference = _order(minutes=5)
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "pending" and balance == BALANCE and calls == []


def test_order_with_a_wisesub_reference_is_never_refunded(monkeypatch):
    _status(monkeypatch, recognized=False)
    user_id, reference = _order(provider_reference="WS_REAL123")
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "pending" and balance == BALANCE


def test_isquare_and_already_settled_orders_are_untouched(monkeypatch):
    _status(monkeypatch, recognized=False)
    a_user, a_ref = _order(provider="isquaredata")
    b_user, b_ref = _order(status="successful")
    c_user, c_ref = _order(status="failed")
    _sweep()
    assert _state(a_user, a_ref)[0] == "pending" and _state(a_user, a_ref)[2] == BALANCE
    assert _state(b_user, b_ref)[0] == "successful" and _state(b_user, b_ref)[2] == BALANCE
    assert _state(c_user, c_ref)[0] == "failed" and _state(c_user, c_ref)[2] == BALANCE


def test_late_confirmation_wins_the_race(monkeypatch):
    """If the order is finalised between the sweep reading it and refunding it, no refund."""
    _status(monkeypatch, recognized=False)
    user_id, reference = _order()
    real = main._refund_refused_wisesub_purchase

    async def finalise_then_refund(transaction, cutoff):
        with db_session() as db:
            q(db, "UPDATE transactions SET status='successful', provider_reference='WS_LATE' WHERE reference=:r",
              {"r": reference})
        return await real(transaction, cutoff)
    monkeypatch.setattr(main, "_refund_refused_wisesub_purchase", finalise_then_refund)
    _sweep()
    status, _, balance = _state(user_id, reference)
    assert status == "successful" and balance == BALANCE


def test_refusal_code_parser_is_strict():
    f = main._wisesub_refusal_code
    assert f(400, {"success": False, "error": {"code": "INSUFFICIENT_FUNDS"}}) == "INSUFFICIENT_FUNDS"
    assert f(400, {"error": {"code": "insufficient_funds"}}) == "INSUFFICIENT_FUNDS"
    assert f(500, {"error": {"code": "INSUFFICIENT_FUNDS"}}) is None      # 5xx never trusted
    assert f(200, {"error": {"code": "INSUFFICIENT_FUNDS"}}) is None
    assert f(400, {"error": "INSUFFICIENT_FUNDS"}) is None
    assert f(400, {"error": {"code": "BAD CODE; DROP"}}) is None
    assert f(400, None) is None and f(400, []) is None and f(None, {}) is None
