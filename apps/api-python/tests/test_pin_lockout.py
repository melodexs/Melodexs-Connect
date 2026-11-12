"""Purchase-PIN lockout.

A PIN has four digits, so it can be guessed in at most 10,000 tries. These tests
prove that every place a PIN is checked shares one lockout, that the lock holds
even against the right PIN, and that it never harms a purchase transaction.
"""
import re
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, pin_lockout, rate_limit
from app.database import db_session, q

client = TestClient(main.app)

PASSWORD = "correct-horse-1"
PIN = "4821"
WRONG = "0000"


def _user(with_pin=True):
    email = f"pin-{secrets.token_hex(4)}@example.com"
    phone = f"081{secrets.randbelow(10**8):08d}"
    r = client.post("/api/register", json={"name": "Pin Test", "email": email, "phone": phone, "password": PASSWORD})
    assert r.status_code == 200, r.text
    uid = r.json()["user"]["id"]
    if with_pin:
        assert client.post("/api/purchase-pin/set", json={"pin": PIN}).status_code == 200
    return uid


def _fund(uid, amount=5000):
    with db_session() as db:
        q(db, "UPDATE users SET balance=:b WHERE id=:id", {"b": amount, "id": uid})


def _balance(uid):
    with db_session() as db:
        return float(q(db, "SELECT balance FROM users WHERE id=:id", {"id": uid}).scalar())


@pytest.fixture(autouse=True)
def _no_ip_limit_interference(monkeypatch):
    """Give the per-IP layer room so the counts under test are the account's."""
    for route in ("/api/purchase-pin/verify", "/api/purchase-pin/change", "/api/purchase-airtime", "/api/purchase-data"):
        monkeypatch.setitem(rate_limit.LIMITS, route, (1000, 900))


def _verify(pin):
    return client.post("/api/purchase-pin/verify", json={"pin": pin})


def _wrong_pins(n, start=1):
    """n different wrong 4-digit PINs, none equal to the real one."""
    out, i = [], start
    while len(out) < n:
        c = f"{i:04d}"
        if c != PIN:
            out.append(c)
        i += 1
    return out


# ---------------------------------------------------------------- the lock itself
def test_the_fifth_wrong_pin_locks_pin_entry():
    _user()
    for pin in _wrong_pins(4):
        assert _verify(pin).status_code == 401
    fifth = _verify(_wrong_pins(1, 50)[0])
    assert fifth.status_code == 429
    assert fifth.headers["retry-after"] == str(15 * 60)
    assert fifth.json()["message"] == pin_lockout.LOCKED_MESSAGE


def test_the_correct_pin_is_refused_while_locked():
    """Otherwise a lock would only slow guessing down, not stop it."""
    _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    r = _verify(PIN)
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) > 0


def test_a_correct_pin_resets_the_counter():
    _user()
    for pin in _wrong_pins(4):
        assert _verify(pin).status_code == 401
    assert _verify(PIN).status_code == 200            # success clears the 4 failures
    for pin in _wrong_pins(4, 200):
        assert _verify(pin).status_code == 401       # still not locked: counter restarted
    assert _verify(PIN).status_code == 200


def test_the_lock_is_per_account():
    a = _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    assert _verify(PIN).status_code == 429
    client.post("/api/logout")
    _user()                                           # a different customer
    assert _verify(PIN).status_code == 200


def test_the_lock_expires(monkeypatch):
    from app import account_lockout
    uid = _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    assert _verify(PIN).status_code == 429
    with db_session() as db:
        # move the unlock time into the past
        q(db, "UPDATE api_rate_limits SET window_start=window_start-2000 WHERE rate_key LIKE 'pin:lock:%'")
    assert _verify(PIN).status_code == 200


def test_repeat_lockouts_escalate():
    _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    with db_session() as db:
        q(db, "UPDATE api_rate_limits SET window_start=window_start-2000 WHERE rate_key LIKE 'pin:lock:%'")
    for pin in _wrong_pins(4, 300):
        assert _verify(pin).status_code == 401
    second = _verify(_wrong_pins(1, 400)[0])
    assert second.status_code == 429
    assert second.headers["retry-after"] == str(60 * 60)


# ---------------------------------------------------------------- every path shares it
def test_failures_on_one_path_lock_every_other_path():
    """The whole point of a single gate: guessing through the purchase endpoint
    must lock the verify endpoint, and the reverse."""
    uid = _user()
    _fund(uid)
    for pin in _wrong_pins(5):
        r = client.post("/api/purchase-airtime", json={"network": "MTN", "phone": "08031234567", "amount": 100, "pin": pin})
        assert r.status_code in (401, 429)
    assert _verify(PIN).status_code == 429
    changed = client.post("/api/purchase-pin/change", json={"currentPin": PIN, "newPin": "9137"})
    assert changed.status_code == 429


def test_change_pin_is_locked_after_wrong_current_pins():
    _user()
    for pin in _wrong_pins(4):
        r = client.post("/api/purchase-pin/change", json={"currentPin": pin, "newPin": "9137"})
        assert r.status_code == 401 and r.json()["message"] == "Current Purchase PIN is incorrect"
    fifth = client.post("/api/purchase-pin/change", json={"currentPin": _wrong_pins(1, 77)[0], "newPin": "9137"})
    assert fifth.status_code == 429
    assert _verify(PIN).status_code == 429


def test_a_locked_purchase_moves_no_money():
    uid = _user()
    _fund(uid, 5000)
    for pin in _wrong_pins(5):
        _verify(pin)
    before = _balance(uid)
    r = client.post("/api/purchase-airtime", json={"network": "MTN", "phone": "08031234567", "amount": 100, "pin": PIN})
    assert r.status_code == 429
    assert _balance(uid) == before
    with db_session() as db:
        n = q(db, "SELECT COUNT(*) FROM transactions WHERE user_id=:u AND type='debit'", {"u": uid}).scalar()
    assert n == 0


def test_wrong_pin_failures_survive_the_purchase_rollback():
    """The purchase paths check the PIN inside a transaction that is rolled back
    when the request fails. The failure count must survive that rollback, or the
    lock would silently never trigger."""
    uid = _user()
    _fund(uid)
    for pin in _wrong_pins(3):
        r = client.post("/api/purchase-airtime", json={"network": "MTN", "phone": "08031234567", "amount": 100, "pin": pin})
        assert r.status_code == 401
    with db_session() as db:
        row = q(db, "SELECT request_count FROM api_rate_limits WHERE rate_key LIKE 'pin:fail:%'").first()
    assert row is not None and row[0] == 3


# ---------------------------------------------------------------- it is not a weapon, and it recovers
def test_pin_lock_does_not_stop_signing_in_or_viewing_the_wallet():
    email = f"pin-{secrets.token_hex(4)}@example.com"
    phone = f"081{secrets.randbelow(10**8):08d}"
    client.post("/api/register", json={"name": "Pin Test", "email": email, "phone": phone, "password": PASSWORD})
    client.post("/api/purchase-pin/set", json={"pin": PIN})
    for pin in _wrong_pins(5):
        _verify(pin)
    assert _verify(PIN).status_code == 429
    assert client.get("/api/bootstrap").json()["loggedIn"] is True
    client.post("/api/logout")
    again = client.post("/api/login", json={"email": email, "password": PASSWORD})
    assert again.status_code == 200


def test_pin_and_login_counters_are_separate():
    _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    with db_session() as db:
        keys = {r[0].split(":")[0] for r in q(db, "SELECT rate_key FROM api_rate_limits WHERE rate_key LIKE '%:fail:%' OR rate_key LIKE '%:lock:%'").all()}
    assert keys == {"pin"}, keys


def test_resetting_the_password_lifts_the_pin_lock(monkeypatch):
    import hashlib
    email = f"pin-{secrets.token_hex(4)}@example.com"
    phone = f"081{secrets.randbelow(10**8):08d}"
    r = client.post("/api/register", json={"name": "Pin Test", "email": email, "phone": phone, "password": PASSWORD})
    uid = r.json()["user"]["id"]
    client.post("/api/purchase-pin/set", json={"pin": PIN})
    for pin in _wrong_pins(5):
        _verify(pin)
    assert _verify(PIN).status_code == 429
    token = secrets.token_hex(32)
    with db_session() as db:
        now_sql = main._database_epoch_millis_sql()
        q(db, f"UPDATE users SET reset_token_hash=:h, reset_token_expires_at={now_sql}+900000 WHERE id=:id",
          {"h": hashlib.sha256(token.encode()).hexdigest(), "id": uid})
    assert client.post("/api/reset-password", json={"token": token, "newPassword": "brand-new-pass-9"}).status_code == 200
    client.post("/api/login", json={"email": email, "password": "brand-new-pass-9"})
    assert _verify(PIN).status_code == 200


def test_raw_user_ids_are_not_stored_in_plain_text():
    uid = _user()
    for pin in _wrong_pins(5):
        _verify(pin)
    with db_session() as db:
        keys = [r[0] for r in q(db, "SELECT rate_key FROM api_rate_limits WHERE rate_key LIKE 'pin:%'").all()]
    assert keys and all(re.fullmatch(r"pin:(fail|lock|strike):[0-9a-f]{32}", k) for k in keys), keys


# ---------------------------------------------------------------- no path can bypass it
def test_no_code_outside_the_gate_compares_a_pin_directly():
    """The build fails if anyone adds a new PIN check that skips the lockout."""
    app_dir = Path(main.__file__).parent
    offenders = []
    for path in sorted(app_dir.glob("*.py")):
        if path.name in {"pin_lockout.py", "security.py"}:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "password_check(" in line and re.search(r"pin|old\b", line, re.I) and "def password_check" not in line:
                offenders.append(f"{path.name}:{n}: {line.strip()[:90]}")
    assert not offenders, offenders


def test_every_pin_endpoint_goes_through_the_gate():
    src = Path(main.__file__).read_text(encoding="utf-8")
    assert src.count("check_pin(user_id,") == 5
