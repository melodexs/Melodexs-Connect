"""ISQUAREDATA's stated reason for refusing an order is kept in the internal note.

Incident 2027-01-01: a 5GB order for plan 313 (listed active, priced at cost, wallet funded)
was refused and auto-refunded, but the note said only "HTTP 400", so nobody could tell why.
The reason is appended AFTER the fixed "rejected the purchase (HTTP 4xx)" prefix the refund
guard matches on, so it can never change who is refunded.
"""
import httpx

from app.provider_base import PurchaseOutcome
from app.provider_isquaredata import IsquareDataAdapter, _rejection_reason
from tests.test_auto_refund_rejected import REJECTED, _arm, _sweep, _state, _status, _tx  # noqa: F401  (_arm is an autouse fixture)


class _Resp:
    def __init__(self, body=None, broken=False):
        self._body, self._broken = body, broken

    def json(self):
        if self._broken:
            raise ValueError("not json")
        return self._body


def test_the_reason_is_captured_from_a_field_error():
    text = _rejection_reason(_Resp({"phone_number": ["Enter a valid MTN number."]}))
    assert text == " [reason: phone_number: Enter a valid MTN number.]"


def test_an_unreadable_or_non_object_reply_adds_nothing():
    assert _rejection_reason(_Resp(broken=True)) == ""
    assert _rejection_reason(_Resp("just text")) == ""
    assert _rejection_reason(_Resp({})) == ""


def test_the_reason_cannot_forge_the_notes_separator_or_control_characters():
    text = _rejection_reason(_Resp({"x": "a | Refunded automatically | b\nc\x00d"}))
    assert "|" not in text and "\n" not in text and "\x00" not in text


def test_the_reason_is_length_capped():
    assert len(_rejection_reason(_Resp({"k": "z" * 5000}))) < 300


def test_a_4xx_purchase_answer_keeps_the_fixed_prefix_then_the_reason(monkeypatch):
    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, *a, **k):
            return httpx.Response(400, json={"plan": ["Plan is either currently inactive or does not exist."]})

    import app.provider_isquaredata as mod
    monkeypatch.setattr(mod.httpx, "AsyncClient", FakeClient)
    adapter = IsquareDataAdapter()
    monkeypatch.setattr(adapter, "_require_configured", lambda: None)
    monkeypatch.setattr(adapter, "_headers", lambda: {})
    import asyncio
    result = asyncio.run(adapter.submit_data_purchase(network="MTN", package_code="313", phone="08137274375", reference="abcdef123456"))
    assert result.outcome == PurchaseOutcome.UNCERTAIN
    assert result.message.startswith("ISQUAREDATA rejected the purchase (HTTP 400)")
    assert "Plan is either currently inactive" in result.message


def test_a_note_with_a_reason_is_still_refunded_by_the_guard(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=True)
    note = REJECTED + " [reason: plan: Plan is either currently inactive or does not exist.]"
    user_id, ref = _tx(description=note)
    _sweep()
    status, description, balance = _state(user_id, ref)
    assert status == "failed" and balance == 237.5 + 1673
    assert "Refunded automatically" in description
    assert description.endswith("[reason: plan: Plan is either currently inactive or does not exist.]")


def test_a_note_with_a_reason_is_still_held_when_the_supplier_does_not_say_no_record(monkeypatch):
    _status(monkeypatch, recognized=False, not_found=False)
    note = REJECTED + " [reason: plan: anything]"
    user_id, ref = _tx(description=note)
    _sweep()
    status, _, balance = _state(user_id, ref)
    assert status == "pending" and balance == 237.5
