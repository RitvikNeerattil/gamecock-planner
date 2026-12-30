"""The JSON routes that compute something: count each request against its sender, and stop
reading a body once it is larger than any real request."""

from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute
from starlette.types import Message

from gamecock.http.errors import error_response
from gamecock.http.limits import charge

# 200 course records take about 80 KB.
MAX_JSON_BYTES = 512 * 1024


class BoundedRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def bounded(request: Request) -> Response:
            charge(request, "compute")
            size = 0

            async def receive() -> Message:
                nonlocal size
                message = await request.receive()
                size += len(message.get("body", b""))
                if size > MAX_JSON_BYTES:
                    # FastAPI turns any other exception into a 400.
                    raise HTTPException(413)
                return message

            try:
                return await handler(Request(request.scope, receive))
            except HTTPException as error:
                if error.status_code != 413:
                    raise
                return error_response(413, "request-too-large", "The request is too large.")

        return bounded
