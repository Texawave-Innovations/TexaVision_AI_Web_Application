"""Request IDs and in-process metrics (no external dependency).

* Every request gets an `X-Request-ID` (a client-supplied one is kept only if it is a short safe token) which is echoed in the
  response and put in the log context, so a user-reported id can be found in the logs.
* Counters (requests by route class / status class, latency sum+count) are exposed in the Prometheus text format to Super Admins
  only (`GET /api/v1/platform/metrics`). Per process: with several workers each would report its own numbers."""
from __future__ import annotations

import contextvars
import logging
import re
import time
import uuid
from collections import defaultdict

request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._\-]{8,64}$")


class Metrics:
    def __init__(self) -> None:
        self.started = time.time()
        self.requests: dict[tuple[str, str], int] = defaultdict(int)       # (method, status class) -> count
        self.latency_sum = 0.0
        self.latency_count = 0
        self.errors_5xx = 0

    def observe(self, method: str, status: int, seconds: float) -> None:
        self.requests[(method, f"{status // 100}xx")] += 1
        self.latency_sum += seconds
        self.latency_count += 1
        if status >= 500:
            self.errors_5xx += 1

    def render(self, gauges: dict[str, float]) -> str:
        out = ["# TYPE texavision_http_requests_total counter"]
        out += [f'texavision_http_requests_total{{method="{m}",status="{s}"}} {n}' for (m, s), n in sorted(self.requests.items())]
        out += ["# TYPE texavision_http_request_seconds_sum counter", f"texavision_http_request_seconds_sum {self.latency_sum:.6f}",
                "# TYPE texavision_http_request_seconds_count counter", f"texavision_http_request_seconds_count {self.latency_count}",
                "# TYPE texavision_uptime_seconds gauge", f"texavision_uptime_seconds {time.time() - self.started:.0f}"]
        for k, v in sorted(gauges.items()):
            out += [f"# TYPE texavision_{k} gauge", f"texavision_{k} {v}"]
        return "\n".join(out) + "\n"


METRICS = Metrics()


class RequestContextMiddleware:
    """Pure ASGI middleware (safe with streaming responses and background tasks)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"), "")
        rid = incoming if _SAFE_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(rid)
        started, status = time.perf_counter(), 500

        async def send_wrapper(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode()))
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            METRICS.observe(scope["method"], status, time.perf_counter() - started)
            request_id_var.reset(token)


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True
