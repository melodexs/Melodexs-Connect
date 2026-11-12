"""The shared error handler must keep the headers an error carries.

It used to build a fresh response and drop them, so no 429 ever sent
Retry-After. These pin the fix at the handler itself.
"""
import asyncio
import json

from fastapi import HTTPException

from app.errors import http_error_handler


def _run(exc):
    return asyncio.run(http_error_handler(None, exc))


def test_retry_after_is_kept():
    r = _run(HTTPException(429, "slow down", headers={"Retry-After": "900"}))
    assert r.status_code == 429 and r.headers["retry-after"] == "900"


def test_an_error_without_headers_still_works():
    r = _run(HTTPException(404, "missing"))
    assert r.status_code == 404 and "retry-after" not in r.headers


def test_the_envelope_is_unchanged():
    r = _run(HTTPException(401, "nope", headers={"X-Test": "1"}))
    assert json.loads(r.body) == {"success": False, "message": "nope"}


def test_list_details_are_not_leaked():
    r = _run(HTTPException(422, [{"loc": ["body", "secret"], "msg": "bad"}]))
    assert json.loads(r.body)["message"] == "Invalid request data"
