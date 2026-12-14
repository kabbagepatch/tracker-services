from fastapi import status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

MAX_BODY_BYTES = 64 * 1024

class ContentLengthMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        content_length = request.headers.get("content-length")
        if content_length is None:
            if request.method in ["POST", "PUT"]:
                return PlainTextResponse("Content-Length is required.", status_code=status.HTTP_411_LENGTH_REQUIRED)
        elif not content_length.isdecimal() or int(content_length) > MAX_BODY_BYTES:
            return PlainTextResponse("Request body is too large.", status_code=413)
        
        return await call_next(request)