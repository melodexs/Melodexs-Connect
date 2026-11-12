from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


async def http_error_handler(request: Request, exc):
    detail = getattr(exc, "detail", "Request failed")
    if isinstance(detail, list):
        detail = "Invalid request data"
    # Keep headers an error carries (e.g. Retry-After on a 429); building a new
    # response here used to drop them silently.
    headers = getattr(exc, "headers", None) or None
    return JSONResponse({"success": False, "message": str(detail)}, status_code=exc.status_code, headers=headers)


async def validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse({"success": False, "message": "Invalid request data"}, status_code=400)


async def unexpected_error_handler(request: Request, exc: Exception):
    # Keep the Node API's JSON error envelope and avoid exposing SQL/provider
    # exception text or request data to clients.
    return JSONResponse({"success": False, "message": "Internal server error"}, status_code=500)

