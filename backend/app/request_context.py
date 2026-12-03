"""
Per-request correlation ID, threaded through logging without changing every
call site's signature.

track_request_id (the ASGI middleware registered in app/main.py) sets
`request_id_var` once per request and clears it afterward. `RequestIdFilter`
reads that ContextVar and stamps it onto every LogRecord emitted during the
request, so grepping server logs for one request_id shows every log line —
across routers, services, and background work kicked off synchronously
during that request — that happened while handling it.

ContextVars are asyncio-task-local, so this stays correct across concurrent
requests without any locking, and correctly reads as "-" for log lines
emitted outside a request (startup, the background scheduler loops).
"""
from __future__ import annotations

import logging
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        return True
