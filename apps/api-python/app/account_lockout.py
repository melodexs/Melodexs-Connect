"""Per-account login lockout, layered on top of the per-IP rate limit.

The IP limit (rate_limit.LIMITS["/api/login"]) stops one address from hammering
the endpoint. It does nothing against an attacker who rotates addresses and
tries many passwords against ONE account. This module closes that gap by
counting wrong passwords per account, whichever address they came from.

Design rules, each of which exists for a reason:

* No schema change. State lives in the existing ``api_rate_limits`` table
  (already in production and in the reviewed-schema guard) under three key
  families, so nothing needs a migration and nothing can boot-fail on deploy:
      acct:fail:<h>   wrong-password counter inside a rolling window
      acct:lock:<h>   present and unexpired while the account is locked
      acct:strike:<h> how many times this account has been locked recently
* ``<h>`` is an HMAC of the lower-cased email, so raw addresses never sit in
  that table and the keys cannot be guessed from an email alone.
* Unknown emails are counted exactly like real ones. Lockout therefore can't
  be used to discover which addresses have accounts, and the response a
  locked account gets is identical whether or not the account exists.
* The lock is checked BEFORE the password is verified, so a locked account
  cannot be used to burn bcrypt CPU, and a correct password does not get
  through while locked (otherwise the lock would not stop a correct guess).
* A successful login clears the counter (the strike count is kept so repeat
  offenders still escalate).
* Locks escalate: 15 minutes, then 1 hour, then 24 hours.
"""
import hashlib
import hmac
import time

from .config import settings
from .database import q

# Wrong passwords tolerated inside FAIL_WINDOW before the account locks.
MAX_FAILURES = 5
FAIL_WINDOW = 15 * 60
# Escalating lock durations by strike number (1st, 2nd, 3rd and later).
LOCK_STEPS = (15 * 60, 60 * 60, 24 * 60 * 60)
# Strikes are forgotten after this long without a new lockout.
STRIKE_MEMORY = 7 * 24 * 60 * 60

LOCKED_MESSAGE = "Too many failed sign-in attempts. Please try again later or reset your password."


def _digest(email: str) -> str:
    secret = (settings.session_secret or "melodex").encode()
    return hmac.new(secret, str(email).strip().lower().encode(), hashlib.sha256).hexdigest()[:32]


def _keys(email: str, family: str = "acct") -> tuple[str, str, str]:
    h = _digest(email)
    return f"{family}:fail:{h}", f"{family}:lock:{h}", f"{family}:strike:{h}"


def _row(db, key):
    return q(db, "SELECT window_start, request_count FROM api_rate_limits WHERE rate_key=:k", {"k": key}).first()


def _put(db, key, window_start, count):
    """Insert or overwrite one counter row (works on SQLite and PostgreSQL)."""
    q(db, """
        INSERT INTO api_rate_limits(rate_key,window_start,request_count) VALUES(:k,:w,:c)
        ON CONFLICT(rate_key) DO UPDATE SET window_start=:w, request_count=:c
    """, {"k": key, "w": int(window_start), "c": int(count)})


def seconds_locked(db, email: str, now: int | None = None, family: str = "acct") -> int:
    """Seconds left on an active lock for this account, or 0 when not locked.

    The lock row stores the unlock time in ``window_start`` so it can be read
    with one indexed lookup.
    """
    now = int(now if now is not None else time.time())
    _, lock_key, _ = _keys(email, family)
    row = _row(db, lock_key)
    if row is None:
        return 0
    return max(0, int(row[0]) - now)


def record_failure(db, email: str, now: int | None = None, family: str = "acct") -> int:
    """Count one wrong password. Returns the lock length in seconds if this
    failure tripped the lock, otherwise 0."""
    now = int(now if now is not None else time.time())
    fail_key, lock_key, strike_key = _keys(email, family)

    row = _row(db, fail_key)
    if row is None or int(row[0]) <= now - FAIL_WINDOW:
        count, start = 1, now
    else:
        count, start = int(row[1]) + 1, int(row[0])
    _put(db, fail_key, start, count)

    locked_for = 0
    if count >= MAX_FAILURES:
        srow = _row(db, strike_key)
        strikes = 1 if srow is None or int(srow[0]) <= now - STRIKE_MEMORY else int(srow[1]) + 1
        locked_for = LOCK_STEPS[min(strikes, len(LOCK_STEPS)) - 1]
        _put(db, strike_key, now, strikes)
        _put(db, lock_key, now + locked_for, 1)   # window_start = unlock time
        _put(db, fail_key, now, 0)                # fresh count after the lock ends
    db.commit()  # persist even if the caller's request later raises
    return locked_for


def clear_failures(db, email: str, family: str = "acct") -> None:
    """A correct password resets the wrong-password counter. Strikes stay so
    an account that keeps getting locked still escalates."""
    fail_key, lock_key, _ = _keys(email, family)
    q(db, "DELETE FROM api_rate_limits WHERE rate_key IN (:a,:b)", {"a": fail_key, "b": lock_key})
    db.commit()


def clear_all(db, email: str, family: str = "acct") -> None:
    """Remove every lockout record for this account, strikes included. Used
    after a successful password reset, which proves control of the inbox."""
    fail_key, lock_key, strike_key = _keys(email, family)
    q(db, "DELETE FROM api_rate_limits WHERE rate_key IN (:a,:b,:c)", {"a": fail_key, "b": lock_key, "c": strike_key})
    db.commit()
