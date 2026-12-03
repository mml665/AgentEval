"""Observe actual wire calls and pinned framework boundaries, never inferred actions."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
import time
from uuid import uuid4

from integrations.career.evidence import redact_secrets, safe_error


def compact(value, limit=12000):
    raw = json.dumps(redact_secrets(value), ensure_ascii=False, default=str)
    return raw if len(raw) <= limit else json.dumps({"truncated": True, "sha256": hashlib.sha256(raw.encode()).hexdigest(), "prefix": raw[:limit]})


def begin(recorder, name, kind, attributes):
    row = {"trace_id": recorder.trace_id, "span_id": uuid4().hex[:16],
           "parent_span_id": recorder.stack[-1] if recorder.stack else recorder.parent,
           "name": name, "kind": kind, "start_ns": time.time_ns(), "end_ns": time.time_ns(),
           "duration_ms": 0, "status": "interrupted", "events": [],
           "attributes": {"evidence.source": "business_instrumentation", "span.open": True, **attributes}}
    recorder.spans.append(row)
    if getattr(recorder, "sink", None):
        recorder.sink()
    return row


def finish(row, status="ok", **attributes):
    row.update(end_ns=time.time_ns(), status=status)
    row["duration_ms"] = (row["end_ns"] - row["start_ns"]) / 1e6
    row["attributes"].pop("span.open", None)
    row["attributes"].update(attributes)


@contextmanager
def model_wire(recorder):
    import httpx
    modules = [httpx]
    try:
        import httpx2
        if httpx2.AsyncClient is not httpx.AsyncClient:
            modules.append(httpx2)
    except ImportError:
        pass
    with ExitStack() as stack:
        for module in modules:
            stack.enter_context(wire_client(recorder, module))
        yield


@contextmanager
def wire_client(recorder, httpx):
    original = httpx.AsyncClient.send
    class Tee(httpx.AsyncByteStream):
        def __init__(self, source, row):
            self.source, self.row, self.data = source, row, bytearray()
            self.exhausted = False
        async def __aiter__(self):
            try:
                async for chunk in self.source:
                    self.data.extend(chunk[:max(0, 32768 - len(self.data))])
                    yield chunk
                self.exhausted = True
                finish(self.row, "error" if self.row["attributes"].get("http.status_code", 200) >= 400 else "ok", **{"output": compact(self.data.decode(errors="replace"))})
                if getattr(recorder, "sink", None):
                    recorder.sink()
            except BaseException as exc:
                finish(self.row, "error", **{"error.type": type(exc).__name__})
                raise
        async def aclose(self):
            await self.source.aclose()
            if not self.exhausted:
                finish(self.row, "interrupted", **{"output": compact(self.data.decode(errors="replace"))})
    async def send(client, request, *args, **kwargs):
        if not request.url.path.endswith("/chat/completions"):
            return await original(client, request, *args, **kwargs)
        if sum(s["kind"] == "llm" for s in recorder.spans) >= 8:
            raise RuntimeError("Per-execution observed model request limit reached")
        try:
            body = json.loads(request.content)
        except (ValueError, httpx.RequestNotRead):
            body = {"input_unavailable": True}
        row = begin(recorder, "model.http", "llm", {"gen_ai.request.model": body.get("model", "unknown"), "input": compact(body)})
        try:
            response = await original(client, request, *args, **kwargs)
            row["attributes"]["http.status_code"] = response.status_code
            if response.is_stream_consumed:
                finish(row, "ok" if response.is_success else "error", output=compact(response.text))
                if getattr(recorder, "sink", None):
                    recorder.sink()
            else:
                response.stream = Tee(response.stream, row)
            return response
        except BaseException as exc:
            finish(row, "error", **{"error.type": safe_error(exc)["type"]})
            raise
    httpx.AsyncClient.send = send
    try:
        yield
    finally:
        httpx.AsyncClient.send = original


@contextmanager
def research_retrieval(recorder):
    from gpt_researcher.context.lexical import LexicalContextCompressor
    original = LexicalContextCompressor.select
    def select(instance, query, max_results):
        row = begin(recorder, "retrieval.keyword", "component", {"input": compact({"query": query, "max_results": max_results})})
        try:
            result = original(instance, query, max_results)
            documents = [{"source": d.metadata.get("source"), "text": d.page_content} for d in result]
            recorder.retrieval.extend(d["source"] for d in documents if d["source"])
            finish(row, output=compact(documents))
            return result
        except BaseException as exc:
            finish(row, "error", **{"error.type": type(exc).__name__})
            raise
    LexicalContextCompressor.select = select
    try:
        yield
    finally:
        LexicalContextCompressor.select = original


@contextmanager
def browser_cells(recorder):
    from browser_use.repl.session import Repl
    original = Repl.call
    async def call(instance, op, code, timeout):
        # This is a native browser REPL cell, NOT a claim of per-click coverage.
        row = begin(recorder, "browser.repl_cell", "browser", {"input": compact({"op": op, "code": code}), "coverage.scope": "native_repl_cell_not_individual_dom_actions"})
        record = {"call_id": row["span_id"], "name": "browser.repl_cell", "arguments": {"op": op, "code": code}}
        recorder.calls.append(record)
        try:
            result = await original(instance, op, code, timeout)
            failed = bool(result.get("error"))
            record.update(status="error" if failed else "ok", output=compact(result))
            finish(row, "error" if failed else "ok", output=compact(result))
            return result
        except BaseException as exc:
            record.update(status="error", error={"type": type(exc).__name__})
            finish(row, "error", **{"error.type": type(exc).__name__})
            raise
    Repl.call = call
    try:
        yield
    finally:
        Repl.call = original
