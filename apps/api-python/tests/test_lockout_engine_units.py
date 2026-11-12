"""Direct tests of the lockout engine's building blocks.

The HTTP tests prove behaviour end to end; these pin the small rules underneath
so a refactor can't quietly change them.
"""
import re

from app import account_lockout as lo
from app.database import db_session, q


def test_digest_is_stable_case_and_space_insensitive():
    assert lo._digest("A@B.com") == lo._digest("  a@b.COM ")
    assert re.fullmatch(r"[0-9a-f]{32}", lo._digest("a@b.com"))


def test_digest_differs_between_accounts():
    assert lo._digest("a@b.com") != lo._digest("c@d.com")


def test_key_families_never_collide():
    acct, pin = lo._keys("x", "acct"), lo._keys("x", "pin")
    assert not set(acct) & set(pin)
    assert all(k.startswith("acct:") for k in acct) and all(k.startswith("pin:") for k in pin)


def test_raw_identifier_never_appears_in_a_key():
    keys = lo._keys("secret.person@example.com")
    assert not any("secret" in k or "example" in k for k in keys)


def test_a_lock_row_stores_the_unlock_time():
    with db_session() as db:
        locked_for = 0
        for _ in range(lo.MAX_FAILURES):
            locked_for = lo.record_failure(db, "unit@example.com", now=10_000)
        assert locked_for == lo.LOCK_STEPS[0]
        assert lo.seconds_locked(db, "unit@example.com", now=10_000) == lo.LOCK_STEPS[0]
        assert lo.seconds_locked(db, "unit@example.com", now=10_000 + lo.LOCK_STEPS[0] - 1) == 1
        assert lo.seconds_locked(db, "unit@example.com", now=10_000 + lo.LOCK_STEPS[0]) == 0


def test_fewer_than_the_limit_never_locks():
    with db_session() as db:
        for _ in range(lo.MAX_FAILURES - 1):
            assert lo.record_failure(db, "few@example.com", now=5_000) == 0
        assert lo.seconds_locked(db, "few@example.com", now=5_000) == 0


def test_failures_outside_the_window_start_a_fresh_count():
    with db_session() as db:
        for _ in range(lo.MAX_FAILURES - 1):
            lo.record_failure(db, "old@example.com", now=1_000)
        # the next failure arrives after the window: it is failure number 1 again
        assert lo.record_failure(db, "old@example.com", now=1_000 + lo.FAIL_WINDOW + 1) == 0
        row = q(db, "SELECT request_count FROM api_rate_limits WHERE rate_key=:k", {"k": lo._keys("old@example.com")[0]}).scalar()
        assert row == 1


def test_lock_steps_escalate_and_cap_at_the_last_step():
    assert list(lo.LOCK_STEPS) == sorted(lo.LOCK_STEPS)
    assert lo.LOCK_STEPS[0] == 15 * 60 and lo.LOCK_STEPS[-1] == 24 * 60 * 60
    with db_session() as db:
        lengths = []
        t = 100_000
        for _ in range(5):                    # five lockouts in a row
            for _ in range(lo.MAX_FAILURES):
                got = lo.record_failure(db, "esc@example.com", now=t)
            lengths.append(got)
            t += lengths[-1] + 1
        assert lengths[:3] == list(lo.LOCK_STEPS)
        assert lengths[3:] == [lo.LOCK_STEPS[-1]] * 2


def test_strikes_are_forgotten_after_the_memory_window():
    with db_session() as db:
        for _ in range(lo.MAX_FAILURES):
            lo.record_failure(db, "mem@example.com", now=1_000)
        later = 1_000 + lo.STRIKE_MEMORY + lo.LOCK_STEPS[0] + 10
        for _ in range(lo.MAX_FAILURES):
            got = lo.record_failure(db, "mem@example.com", now=later)
        assert got == lo.LOCK_STEPS[0]           # first-offence length again


def test_clear_failures_keeps_strikes_but_clear_all_removes_them():
    with db_session() as db:
        for _ in range(lo.MAX_FAILURES):
            lo.record_failure(db, "clr@example.com", now=2_000)
        strike = lo._keys("clr@example.com")[2]
        lo.clear_failures(db, "clr@example.com")
        assert q(db, "SELECT COUNT(*) FROM api_rate_limits WHERE rate_key=:k", {"k": strike}).scalar() == 1
        lo.clear_all(db, "clr@example.com")
        assert q(db, "SELECT COUNT(*) FROM api_rate_limits WHERE rate_key=:k", {"k": strike}).scalar() == 0


def test_the_upsert_overwrites_instead_of_duplicating():
    with db_session() as db:
        lo._put(db, "unit:key", 1, 1)
        lo._put(db, "unit:key", 2, 9)
        rows = q(db, "SELECT window_start, request_count FROM api_rate_limits WHERE rate_key='unit:key'").all()
        assert [tuple(r) for r in rows] == [(2, 9)]
