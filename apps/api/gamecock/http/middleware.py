import logging
from time import perf_counter

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

access_log = logging.getLogger("uvicorn.error.gamecock_access")


class HTTPPolicy:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method = scope["method"]
        started_at = perf_counter()
        status = 500
        response_started = False

        async def send_with_policy(message: Message) -> None:
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Content-Type-Options"] = "nosniff"
                headers["X-Frame-Options"] = "DENY"
                headers["Referrer-Policy"] = "no-referrer"
                headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                if method == "POST":
                    headers["Cache-Control"] = "no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_with_policy)
        except Exception:
            if response_started:
                # A response cannot be replaced after ASGI has sent its headers.
                raise RuntimeError("HTTP response interrupted") from None
            response = JSONResponse({"detail": "Internal server error"}, status_code=500)
            await response(scope, receive, send_with_policy)
        finally:
            route_template = getattr(scope.get("route"), "path", None) or "<unmatched>"
            access_log.info(
                "%s %s %d %.2fms",
                method,
                route_template,
                status,
                (perf_counter() - started_at) * 1000,
            )
