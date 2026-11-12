"""The airtime minimum must be one number everywhere.

WiseSub rejected a 50 naira Glo order with HTTP 422 on Nov 10 2026 while 100
naira orders succeeded on every network. The app still advertised 50, so the
customer was charged and the order stuck pending. The API, the page and the
rule must agree so that can't happen again.
"""
import re
import secrets
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, rate_limit
from app.config import MAX_AIRTIME_NAIRA, MIN_AIRTIME_NAIRA
from app.database import db_session, q

WEB = Path(__file__).resolve().parents[3] / "apps" / "web"
PAGE = (WEB / "buy-airtime.html").read_text(encoding="utf-8")
client = TestClient(main.app)


def test_the_minimum_is_one_hundred_naira():
    assert MIN_AIRTIME_NAIRA == 100 and MAX_AIRTIME_NAIRA == 50000


def test_the_page_advertises_the_same_limits_as_the_api():
    assert f"Amount (₦{MIN_AIRTIME_NAIRA} – ₦{MAX_AIRTIME_NAIRA:,})" in PAGE
    assert f'min="{MIN_AIRTIME_NAIRA}" max="{MAX_AIRTIME_NAIRA}"' in PAGE
    assert f"amount < {MIN_AIRTIME_NAIRA} || amount > {MAX_AIRTIME_NAIRA}" in PAGE


def test_no_quick_pick_is_below_the_minimum():
    picks = re.search(r"QUICK_AMOUNTS = \[([^\]]*)\]", PAGE).group(1)
    assert all(int(x) >= MIN_AIRTIME_NAIRA for x in picks.replace(" ", "").split(","))


def test_the_old_fifty_naira_floor_is_gone_from_the_page_and_api():
    api = Path(main.__file__).read_text(encoding="utf-8")
    # \b so the electricity floor (amount < 500) is not mistaken for the old airtime one
    assert not re.search(r"amount < 50\b", api) and not re.search(r"amount < 50\b", PAGE)
    assert "₦50 " not in PAGE and "₦50," not in PAGE.replace("₦50,000", "")


@pytest.mark.parametrize("amount", [1, 49, 50, 99])
def test_amounts_below_the_minimum_are_refused_before_any_money_moves(amount, monkeypatch):
    monkeypatch.setitem(rate_limit.LIMITS, "/api/purchase-airtime", (1000, 900))
    email = f"min-{secrets.token_hex(4)}@example.com"
    r = client.post("/api/register", json={"name": "Min Test", "email": email, "phone": f"081{secrets.randbelow(10**8):08d}", "password": "correct-horse-1"})
    uid = r.json()["user"]["id"]
    client.post("/api/purchase-pin/set", json={"pin": "4821"})
    with db_session() as db:
        q(db, "UPDATE users SET balance=1000 WHERE id=:id", {"id": uid})
    res = client.post("/api/purchase-airtime", json={"network": "Glo", "phone": "08152131742", "amount": amount, "pin": "4821"})
    assert res.status_code == 400
    assert f"₦{MIN_AIRTIME_NAIRA}" in res.json()["message"]
    with db_session() as db:
        assert float(q(db, "SELECT balance FROM users WHERE id=:id", {"id": uid}).scalar()) == 1000
        assert q(db, "SELECT COUNT(*) FROM transactions WHERE user_id=:id AND type='debit'", {"id": uid}).scalar() == 0
