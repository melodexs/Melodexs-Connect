"""Purchase-PIN lockout: one gate for every place a PIN is checked.

A purchase PIN is four digits, so there are only 10,000 possibilities. The IP
rate limit alone does not stop someone who holds a stolen login and rotates
addresses. This locks PIN entry for the ACCOUNT after repeated wrong PINs,
reusing the engine that protects sign-in (account_lockout) under its own key
family so the two counters never mix.

Why one function, ``check_pin``:
  Five endpoints verify a PIN (verify, change, and the data / airtime / biller
  purchases). If each did its own comparison, one forgotten path would be an
  open door. Every path calls check_pin, and a test fails the build if any code
  outside this module compares a PIN directly.

Why failures are written in a SEPARATE session:
  The purchase paths check the PIN inside a transaction that holds a
  ``SELECT ... FOR UPDATE`` lock on the user's wallet row. Committing from that
  session to save a counter would release the lock and commit half a purchase,
  and simply raising afterwards would roll the counter back, so the lock would
  silently never trigger. A short-lived second session saves the counter no
  matter what happens to the purchase transaction, and never touches its lock.

Scope: only PIN entry is locked. The customer can still sign in and view their
wallet; they just cannot spend until the lock ends (15 min, then 1 h, then 24 h).
"""
from fastapi import HTTPException

from . import account_lockout as lockout
from .database import db_session
from .security import password_check

FAMILY = "pin"
LOCKED_MESSAGE = "Too many incorrect Purchase PIN attempts. Purchases are paused, please try again later."


def _subject(user_id) -> str:
    return f"user:{int(user_id)}"


def check_pin(user_id, pin: str, stored_hash: str, *, wrong_message: str = "Incorrect Purchase PIN") -> None:
    """Raise unless ``pin`` matches ``stored_hash`` and the account isn't locked.

    * locked  -> 429 + Retry-After, and the PIN is not even compared, so a
      correct guess cannot get through while the lock is active;
    * wrong   -> the failure is counted (own session) and 401, or 429 if that
      failure tripped the lock;
    * right   -> the counter is cleared.
    """
    subject = _subject(user_id)

    with db_session() as gate:
        wait = lockout.seconds_locked(gate, subject, family=FAMILY)
    if wait:
        raise HTTPException(429, LOCKED_MESSAGE, headers={"Retry-After": str(wait)})

    if not password_check(str(pin), stored_hash):
        with db_session() as gate:
            locked_for = lockout.record_failure(gate, subject, family=FAMILY)
        if locked_for:
            raise HTTPException(429, LOCKED_MESSAGE, headers={"Retry-After": str(locked_for)})
        raise HTTPException(401, wrong_message)

    with db_session() as gate:
        lockout.clear_failures(gate, subject, family=FAMILY)


def clear_pin_lock(db, user_id) -> None:
    """Forget all PIN failures and strikes for a user (used when a PIN is
    successfully reset by another proven route)."""
    lockout.clear_all(db, _subject(user_id), family=FAMILY)
