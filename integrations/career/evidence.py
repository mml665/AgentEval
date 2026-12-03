"""Small wire recorder usable by the Career Python 3.10 environment."""
from contextlib import contextmanager
from contextvars import ContextVar
import re
import os
import time
import asyncio
from uuid import uuid4

CURRENT = ContextVar("career_evidence", default=None)


def redact_secrets(value):
    secrets = [os.environ[key] for key in ("DASHSCOPE_API_KEY", "OPENAI_API_KEY") if os.environ.get(key)]
    if isinstance(value, str):
        for secret in sorted(secrets, key=len, reverse=True):
            value = value.replace(secret, "[REDACTED]")
        return value
    if isinstance(value, list):
        return [redact_secrets(item) for item in value]
    if isinstance(value, dict):
        return {redact_secrets(key): redact_secrets(item) for key, item in value.items()}
    return value


def safe_error(exc):
    """Provider bodies may contain user data: export codes, never raw messages."""
    response = getattr(exc, "response", None)
    if response is None and exc.__cause__ is not None:
        response = getattr(exc.__cause__, "response", None)
    result = {"type": type(exc).__name__}
    if response is not None:
        result["http_status"] = response.status_code
        try:
            body = response.json()
            error = body.get("error", body)
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", code):
                result["provider_code"] = code
        except (ValueError, AttributeError, TypeError):
            pass
    return redact_secrets(result)


class Evidence:
    def __init__(self, traceparent):
        if not re.fullmatch(r"00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}", traceparent or ""):
            raise ValueError("A valid version-00 traceparent is required")
        _, self.trace_id, self.parent, _ = traceparent.split("-")
        if int(self.trace_id, 16) == 0 or int(self.parent, 16) == 0:
            raise ValueError("Zero trace identities are invalid")
        self.spans, self.calls, self.steps, self.retrieval = [], [], [], []
        self.stack, self.requests, self.component_requests = [], [], []
        self.complete = True
        self.fallbacks = []

    @contextmanager
    def span(self, name, kind, **attributes):
        row = {"trace_id": self.trace_id, "span_id": uuid4().hex[:16],
               "parent_span_id": self.stack[-1] if self.stack else self.parent,
               "name": name, "kind": kind, "start_ns": time.time_ns(),
               "status": "ok", "attributes": {"evidence.source": "business_instrumentation", **attributes},
               "events": []}
        self.spans.append(row)
        self.stack.append(row["span_id"])
        token = CURRENT.set(self)
        try:
            yield row
        except BaseException as exc:
            row["status"] = "interrupted" if isinstance(exc, asyncio.CancelledError) else "error"
            row["attributes"]["error.type"] = safe_error(exc)["type"]
            raise
        finally:
            row["end_ns"] = time.time_ns()
            row["duration_ms"] = (row["end_ns"] - row["start_ns"]) / 1e6
            self.stack.pop()
            CURRENT.reset(token)

    def response(self, output, **extra):
        channels = ["tool_calls", "workflow_steps"] if self.complete else []
        return {"output": output, "observations": {"tool_calls": self.calls,
                "workflow_steps": self.steps, "retrieval_results": self.retrieval},
                "observations_complete": channels, "trace_spans": self.spans,
                "evidence_provenance": {"tool_calls": "business_instrumentation",
                    "workflow_steps": "business_instrumentation", "retrieval_results": "business_instrumentation"},
                "runtime": {"model_requests": self.requests, "component_requests": self.component_requests,
                            "fallbacks": self.fallbacks}, **extra}
