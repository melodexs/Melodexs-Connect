"""check_pin in isolation: ordering and bookkeeping rules."""
import pytest
from fastapi import HTTPException

from app import pin_lockout
from app.database import db_session, q
from app.security import password_hash

HASH = password_hash("4821")


def _rows(prefix):
    with db_session() as db:
        return [tuple(r) for r in q(db, "SELECT rate_key, request_count FROM api_rate_limits WHERE rate_key LIKE :p ORDER BY rate_key", {"p": prefix + "%"}).all()]


def test_the_subject_is_the_user_id_as_text():
    assert pin_lockout._subject(7) == "user:7"
    assert pin_lockout._subject("7") == "user:7"


def test_a_correct_pin_passes_and_leaves_no_failures():
    pin_lockout.check_pin(101, "4821", HASH)
    assert _rows("pin:fail") == []


def test_a_wrong_pin_raises_401_with_the_default_message():
    with pytest.raises(HTTPException) as e:
        pin_lockout.check_pin(102, "0000", HASH)
    assert e.value.status_code == 401 and e.value.detail == "Incorrect Purchase PIN"


def test_the_message_can_be_customised_for_the_change_pin_flow():
    with pytest.raises(HTTPException) as e:
        pin_lockout.check_pin(103, "0000", HASH, wrong_message="Current Purchase PIN is incorrect")
    assert e.value.detail == "Current Purchase PIN is incorrect"


def test_each_wrong_pin_adds_exactly_one_failure():
    for _ in range(3):
        with pytest.raises(HTTPException):
            pin_lockout.check_pin(104, "0000", HASH)
    assert _rows("pin:fail")[0][1] == 3


def test_users_are_counted_separately():
    with pytest.raises(HTTPException):
        pin_lockout.check_pin(105, "0000", HASH)
    with pytest.raises(HTTPException):
        pin_lockout.check_pin(106, "0000", HASH)
    assert [c for _, c in _rows("pin:fail")] == [1, 1]


def test_the_lock_message_and_retry_after_on_the_fifth_miss():
    for _ in range(4):
        with pytest.raises(HTTPException):
            pin_lockout.check_pin(107, "0000", HASH)
    with pytest.raises(HTTPException) as e:
        pin_lockout.check_pin(107, "0000", HASH)
    assert e.value.status_code == 429 and e.value.detail == pin_lockout.LOCKED_MESSAGE
    assert e.value.headers["Retry-After"] == str(15 * 60)


def test_while_locked_the_pin_is_not_even_compared(monkeypatch):
    for _ in range(5):
        with pytest.raises(HTTPException):
            pin_lockout.check_pin(108, "0000", HASH)
    def boom(*a, **k):
        raise AssertionError("compared a PIN while locked")
    monkeypatch.setattr(pin_lockout, "password_check", boom)
    with pytest.raises(HTTPException) as e:
        pin_lockout.check_pin(108, "4821", HASH)
    assert e.value.status_code == 429


def test_clear_pin_lock_removes_failures_locks_and_strikes():
    for _ in range(5):
        with pytest.raises(HTTPException):
            pin_lockout.check_pin(109, "0000", HASH)
    assert _rows("pin:")
    with db_session() as db:
        pin_lockout.clear_pin_lock(db, 109)
    assert _rows("pin:") == []
    pin_lockout.check_pin(109, "4821", HASH)
