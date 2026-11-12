"""The PIN lockout must hold on the biller purchase paths too.

test_pin_lockout.py drives verify, change and airtime over HTTP. Electricity,
TV and result-PIN purchases share a separate purchase core, so they get their
own proof here instead of relying on a source-level count alone.
"""
import pytest

from app import pin_lockout, rate_limit
from app.database import db_session, q
from tests.test_isquaredata_billers import (  # noqa: F401  (fixtures reused on purpose)
    _cleanup_biller_test_rows, account, client, fund, isquare_enabled, login, set_purchase_outcome,
)

ELECTRICITY = {"service_id": 19, "meter_type": "prepaid", "meter_number": "1111111111111",
               "phone_number": "08012345678", "customer_name": "ADIGUN SHERIF", "amount": 5000}
CABLE = {"service_id": 3, "plan_id": 32, "smartcard": "1234567890", "phone_number": "08012345678",
         "customer_name": "TEST", "amount": 4400}
EDUCATION = {"service_id": 11, "quantity": 1, "email_address": "biller@example.com", "phone_number": "08012345678"}


@pytest.fixture(autouse=True)
def _room_for_the_account_counter(monkeypatch):
    for route in ("/api/purchase-electricity", "/api/purchase-cable", "/api/purchase-education",
                  "/api/purchase-pin/verify", "/api/purchase-airtime"):
        monkeypatch.setitem(rate_limit.LIMITS, route, (1000, 900))


def _wrong(n, start=1):
    out, i = [], start
    while len(out) < n:
        c = f"{i:04d}"
        if c != "1234":
            out.append(c)
        i += 1
    return out


def _balance(uid):
    with db_session() as db:
        return float(q(db, "SELECT balance FROM users WHERE id=:id", {"id": uid}).scalar())


def _setup(client, monkeypatch):
    email, uid = account(client)
    login(client, email)
    fund(uid, 50000)
    set_purchase_outcome(monkeypatch)
    return uid


def test_wrong_pins_on_electricity_lock_the_account(client, isquare_enabled, monkeypatch):
    uid = _setup(client, monkeypatch)
    for pin in _wrong(4):
        assert client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": pin, "requestId": f"e{pin}"}).status_code == 401
    fifth = client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": _wrong(1, 60)[0], "requestId": "e5"})
    assert fifth.status_code == 429 and fifth.json()["message"] == pin_lockout.LOCKED_MESSAGE
    assert int(fifth.headers["retry-after"]) > 0
    assert _balance(uid) == 50000


def test_the_right_pin_is_refused_on_electricity_while_locked(client, isquare_enabled, monkeypatch):
    uid = _setup(client, monkeypatch)
    for pin in _wrong(5):
        client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": pin, "requestId": f"x{pin}"})
    r = client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": "1234", "requestId": "right"})
    assert r.status_code == 429
    assert _balance(uid) == 50000
    with db_session() as db:
        assert q(db, "SELECT COUNT(*) FROM transactions WHERE user_id=:u AND type='debit'", {"u": uid}).scalar() == 0


def test_guessing_through_electricity_locks_cable_and_education(client, isquare_enabled, monkeypatch):
    _setup(client, monkeypatch)
    for pin in _wrong(5):
        client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": pin, "requestId": f"g{pin}"})
    cable = client.post("/api/purchase-cable", json={**CABLE, "pin": "1234", "requestId": "c1"})
    edu = client.post("/api/purchase-education", json={**EDUCATION, "pin": "1234", "requestId": "d1"})
    assert cable.status_code == 429 and edu.status_code == 429


def test_guessing_through_a_biller_locks_airtime_and_verify(client, isquare_enabled, monkeypatch):
    _setup(client, monkeypatch)
    for pin in _wrong(5):
        client.post("/api/purchase-cable", json={**CABLE, "pin": pin, "requestId": f"k{pin}"})
    assert client.post("/api/purchase-pin/verify", json={"pin": "1234"}).status_code == 429
    airtime = client.post("/api/purchase-airtime", json={"network": "MTN", "phone": "08031234567", "amount": 100, "pin": "1234"})
    assert airtime.status_code == 429


def test_a_correct_biller_purchase_still_works_and_clears_failures(client, isquare_enabled, monkeypatch):
    uid = _setup(client, monkeypatch)
    for pin in _wrong(3):
        assert client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": pin, "requestId": f"c{pin}"}).status_code == 401
    ok = client.post("/api/purchase-electricity", json={**ELECTRICITY, "pin": "1234", "requestId": "good"})
    assert ok.status_code == 202
    assert _balance(uid) == 45000
    with db_session() as db:
        assert q(db, "SELECT COUNT(*) FROM api_rate_limits WHERE rate_key LIKE 'pin:fail:%'").scalar() == 0
