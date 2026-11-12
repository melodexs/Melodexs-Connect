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
