"""Account lockout, working together with the per-IP login rate limit.

The IP limit stops one address; lockout stops many addresses attacking one
account. These tests prove both layers and, just as important, that lockout
cannot be turned into a way to find accounts or to lock a customer out for good.
"""
import secrets

import pytest
from fastapi.testclient import TestClient

from app import account_lockout, main, rate_limit
from app.database import db_session, q

client = TestClient(main.app)

PASSWORD = "correct-horse-1"


def _email():
    return f"lock-{secrets.token_hex(4)}@example.com"


def _register(email=None):
    email = email or _email()
    phone = f"081{secrets.randbelow(10**8):08d}"
    r = client.post("/api/register", json={"name": "Lock Test", "email": email, "phone": phone, "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.post("/api/logout")
    return email


def _login(email, password=PASSWORD, ip=None):
    headers = {"x-forwarded-for": ip} if ip else {}
    return client.post("/api/login", json={"email": email, "password": password}, headers=headers)


@pytest.fixture(autouse=True)
def _no_ip_limit_interference(monkeypatch):
    """Isolate the account layer: give the IP layer room so the counts under
    test are the account's, then test the IP layer separately below."""
    monkeypatch.setitem(rate_limit.LIMITS, "/api/login", (1000, 900))


def _fail(email, n):
    last = None
    for _ in range(n):
        last = _login(email, "wrong-password")
    return last


def _db_scalar(sql, params=None):
    with db_session() as db:
        return q(db, sql, params or {}).scalar()


# ---------------------------------------------------------------- core flow

def test_wrong_passwords_below_the_threshold_still_return_401():
    email = _register()
    for _ in range(account_lockout.MAX_FAILURES - 1):
        r = _login(email, "wrong-password")
        assert r.status_code == 401
        assert r.json()["message"] == "Invalid email or password"


def test_the_fifth_wrong_password_locks_the_account_with_retry_after():
    email = _register()
    r = _fail(email, account_lockout.MAX_FAILURES)
    assert r.status_code == 429
    assert r.json()["message"] == account_lockout.LOCKED_MESSAGE
    assert int(r.headers["retry-after"]) == account_lockout.LOCK_STEPS[0]


def test_the_correct_password_is_refused_while_locked():
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES)
    r = _login(email, PASSWORD)
    assert r.status_code == 429, "a lock that lets the right password through would not stop a correct guess"
    assert "session_token" not in r.json()


def test_a_successful_login_resets_the_failure_count():
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES - 1)
    assert _login(email, PASSWORD).status_code == 200
    client.post("/api/logout")
    # The earlier near-miss no longer counts: it takes a full set again to lock.
    for _ in range(account_lockout.MAX_FAILURES - 1):
        assert _login(email, "wrong-password").status_code == 401


def test_lock_expires_and_the_customer_can_log_in_again(monkeypatch):
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES)
    assert _login(email, PASSWORD).status_code == 429
    # Move time past the first lock step.
    real = account_lockout.time.time
    monkeypatch.setattr(account_lockout.time, "time", lambda: real() + account_lockout.LOCK_STEPS[0] + 5)
    assert _login(email, PASSWORD).status_code == 200


def test_failures_outside_the_window_do_not_add_up(monkeypatch):
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES - 1)
    real = account_lockout.time.time
    monkeypatch.setattr(account_lockout.time, "time", lambda: real() + account_lockout.FAIL_WINDOW + 5)
    # The old failures have aged out, so one more is just the first of a new run.
    assert _login(email, "wrong-password").status_code == 401


def test_locks_escalate_for_repeat_offenders(monkeypatch):
    email = _register()
    real = account_lockout.time.time
    offset = {"v": 0}
    monkeypatch.setattr(account_lockout.time, "time", lambda: real() + offset["v"])
    seen = []
    for strike in range(len(account_lockout.LOCK_STEPS) + 1):
        r = _fail(email, account_lockout.MAX_FAILURES)
        assert r.status_code == 429
        seen.append(int(r.headers["retry-after"]))
        offset["v"] += seen[-1] + 5          # wait the lock out, then offend again
    steps = list(account_lockout.LOCK_STEPS)
    assert seen[:3] == steps
    assert seen[3] == steps[-1], "after the last step the lock stays at the maximum"


# --------------------------------------------------- not a way to find accounts

def test_unknown_emails_lock_exactly_like_real_ones():
    ghost = f"ghost-{secrets.token_hex(4)}@example.com"
    real = _register()
    for email in (ghost, real):
        for _ in range(account_lockout.MAX_FAILURES - 1):
            assert _login(email, "nope").status_code == 401
        r = _login(email, "nope")
        assert r.status_code == 429
        assert r.json()["message"] == account_lockout.LOCKED_MESSAGE
    ghost_r, real_r = _login(ghost, "x"), _login(real, "x")
    assert ghost_r.status_code == real_r.status_code == 429
    assert ghost_r.json() == real_r.json()


def test_email_case_and_spacing_cannot_dodge_the_lock():
    email = _register()
    variants = [email.upper(), f"  {email}  ", email.title(), email]
    for i in range(account_lockout.MAX_FAILURES):
        _login(variants[i % len(variants)], "wrong-password")
    assert _login(email, PASSWORD).status_code == 429


def test_one_accounts_lock_does_not_touch_another():
    victim, bystander = _register(), _register()
    _fail(victim, account_lockout.MAX_FAILURES)
    assert _login(victim, PASSWORD).status_code == 429
    assert _login(bystander, PASSWORD).status_code == 200


def test_raw_emails_are_never_written_to_the_rate_table():
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES)
    keys = [r[0] for r in db_rows("SELECT rate_key FROM api_rate_limits")]
    assert any(k.startswith("acct:") for k in keys)
    assert not any(email.split("@")[0] in k for k in keys)


def db_rows(sql):
    with db_session() as db:
        return q(db, sql).all()


# ------------------------------------------------- works with the IP rate limit

def test_lockout_holds_even_when_every_attempt_comes_from_a_new_ip(monkeypatch):
    """The whole point: rotating addresses defeats the IP limit but not this."""
    monkeypatch.setitem(rate_limit.LIMITS, "/api/login", (3, 900))
    monkeypatch.setattr(main, "_rate_key", lambda request: f"ip-{secrets.token_hex(4)}:{request.url.path}")
    email = _register()
    codes = [_login(email, "wrong-password").status_code for _ in range(account_lockout.MAX_FAILURES)]
    assert codes[-1] == 429
    assert _login(email, PASSWORD).status_code == 429


def test_the_ip_limit_still_applies_on_top_of_the_account_lock(monkeypatch):
    monkeypatch.setitem(rate_limit.LIMITS, "/api/login", (3, 900))
    monkeypatch.setattr(main, "_rate_key", lambda request: f"fixed-ip:{request.url.path}")
    # One address hammering many different accounts is stopped by the IP layer.
    results = [_login(f"nobody{i}-{secrets.token_hex(3)}@example.com", "x") for i in range(5)]
    assert [r.status_code for r in results[:3]] == [401, 401, 401]
    assert all(r.status_code == 429 for r in results[3:])
    assert results[3].json()["message"] == "Too many login attempts. Please try again later."


def test_the_two_layers_give_different_messages():
    assert account_lockout.LOCKED_MESSAGE != "Too many login attempts. Please try again later."


# ----------------------------------------------------------- recovery paths

def test_a_password_reset_lifts_the_lock_and_the_strike_history():
    import hashlib
    email = _register()
    _fail(email, account_lockout.MAX_FAILURES)
    assert _login(email, PASSWORD).status_code == 429
    token = secrets.token_hex(32)
    with db_session() as db:
        q(db, f"UPDATE users SET reset_token_hash=:h, reset_token_expires_at={main._database_epoch_millis_sql()} + 900000 WHERE LOWER(email)=:e",
          {"h": hashlib.sha256(token.encode()).hexdigest(), "e": email})
    r = client.post("/api/reset-password", json={"token": token, "newPassword": "brand-new-pass-9"})
    assert r.status_code == 200, r.text
    assert _login(email, "brand-new-pass-9").status_code == 200
    remaining = [k for (k,) in db_rows("SELECT rate_key FROM api_rate_limits") if k.startswith("acct:")]
    assert remaining == [], "strikes are wiped too, so a reset isn't punished later"


def test_failed_reset_attempts_do_not_lock_the_account():
    email = _register()
    for _ in range(account_lockout.MAX_FAILURES + 2):
        client.post("/api/reset-password", json={"token": "0" * 64, "newPassword": "whatever-123"})
    assert _login(email, PASSWORD).status_code == 200


def test_forgot_password_is_not_a_way_to_lock_someone_out():
    email = _register()
    for _ in range(account_lockout.MAX_FAILURES + 2):
        client.post("/api/forgot-password", json={"email": email})
    assert _login(email, PASSWORD).status_code == 200


# ------------------------------------------------------------- module details

def test_digest_is_stable_case_insensitive_and_not_the_email():
    a = account_lockout._digest("Person@Example.com")
    assert a == account_lockout._digest("  person@example.com ")
    assert "person" not in a and len(a) == 32


def test_no_schema_change_is_required():
    """Lockout reuses api_rate_limits, which production already has and the
    schema guard already knows, so deploying it needs no migration."""
    import inspect
    src = inspect.getsource(account_lockout)
    assert "CREATE TABLE" not in src and "ALTER TABLE" not in src
    from app.schema_check import EXPECTED_COLUMNS
    assert "api_rate_limits" in EXPECTED_COLUMNS
