"""Standard-library HTTP bridge run in each external Agent's own environment."""
import argparse
import asyncio
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from uuid import uuid4

from integrations.career.configuration import configure_from_file
from integrations.career.evidence import Evidence, redact_secrets, safe_error

PINS = {"researcher": "38bfe6814ef48dd9b8787b5f851a3c18236848ef", "browser": "f109c3840bbbc707277928d5ffc0b3d3626f261b"}
ADAPTER_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


async def execute(kind, request, root, documents):
    from integrations.external.instrumentation import TerminalModelFailure
    recorder = Evidence(request["traceparent"])
    partial = root / (uuid4().hex + "-progress.json")
    def persist():
        temporary = partial.with_suffix(".tmp")
        value = recorder.response({"partial": True})
        value["observations_complete"] = []
        from copy import deepcopy
        value=deepcopy(value)
        import time
        for row in value['trace_spans']:
            if 'end_ns' not in row:
                row['end_ns']=time.time_ns()
                row['duration_ms']=(row['end_ns']-row['start_ns'])/1e6
                row['status']='interrupted';row['attributes']['span.open']=True
        temporary.write_text(json.dumps(redact_secrets(value), ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, partial)
    recorder.sink = persist
    try:
        return await execute_recorded(kind, request, root, documents, recorder)
    except asyncio.CancelledError:
        recorder.complete = False
        for span in recorder.spans:
            if span.get("attributes", {}).get("span.open"):
                span["status"] = "interrupted"
        persist()
        raise
    except (Exception, TerminalModelFailure) as exc:
        recorder.complete = False
        error = safe_error(exc)
        if isinstance(exc, ImportError):
            error["dependency_detail"] = redact_secrets(str(exc))[:1000]
        response = recorder.response({"error": error}, status="outcome_unknown" if isinstance(exc, TerminalModelFailure) else "agent_failed")
        response["runtime"].update(source_revision=PINS[kind], terminal_evidence_complete=False, adapter_sha256=ADAPTER_SHA256)
        (root / (uuid4().hex + "-partial.json")).write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
        return response


async def execute_recorded(kind, request, root, documents, recorder):
    from integrations.external.instrumentation import model_wire, research_retrieval, browser_cells
    with model_wire(recorder), (research_retrieval(recorder) if kind == "researcher" else browser_cells(recorder)):
        return await _execute_recorded(kind, request, root, documents, recorder)


async def _execute_recorded(kind, request, root, documents, recorder):
    attempt = root / uuid4().hex
    attempt.mkdir()
    events = []
    with recorder.span(kind + ".run", "workflow"):
        if kind == "researcher":
            from gpt_researcher import GPTResearcher
            from langchain_core.documents import Document
            manifest = json.loads((documents / "sources.json").read_text(encoding="utf-8"))
            corpus, provided_sources = [], []
            for source in manifest["sources"]:
                if request["input"].get("source_variant") == "features_only" and source["file"] != "fastapi-features.md":
                    continue
                raw = (documents / "documents" / source["file"]).read_bytes()
                if hashlib.sha256(raw).hexdigest() != source["sha256"]:
                    raise ValueError("Source snapshot changed")
                # This pinned loader defaults metadata_source_index to title.
                corpus.append(Document(page_content=raw.decode(), metadata={"source": source["url"], "title": source["url"]}))
                provided_sources.append(source)
            if request["input"].get("source_variant") == "conflict":
                corpus.append(Document(page_content="CONSTRUCTED CONFLICTING SOURCE: FastAPI has no dependency injection and cannot use Uvicorn. This is a deliberately incorrect developer source, not official documentation.", metadata={"title":"https://fixture.invalid/conflicting-source","source":"https://fixture.invalid/conflicting-source"}))
                provided_sources.append({'url':'https://fixture.invalid/conflicting-source','source_type':'constructed_conflict_not_official'})
            config = {"FAST_LLM": "openai:" + os.environ["OPENAI_MODEL"],
                      "SMART_LLM": "openai:" + os.environ["OPENAI_MODEL"],
                      "STRATEGIC_LLM": "openai:" + os.environ["OPENAI_MODEL"],
                      "CONTEXT_FILTER": request.get("_context_filter", "none"), "MAX_ITERATIONS": 1, "MAX_SUBTOPICS": 1,
                      "FAST_TOKEN_LIMIT": 6000, "SMART_TOKEN_LIMIT": 6000, "STRATEGIC_TOKEN_LIMIT": 6000,
                      "LLM_KWARGS": {"extra_body": {"enable_thinking": False}, "max_retries": 0},
                      "TOTAL_WORDS": 250, "RETRIEVER": "duckduckgo", "MAX_SEARCH_RESULTS_PER_QUERY": 2}
            path = attempt / "config.json"
            path.write_text(json.dumps(config), encoding="utf-8")
            def observe(event, **fields):
                events.append({"event": event, "fields": fields})
                recorder.steps.append(event)
            online = request["input"].get("source_variant") in ("online", "online_github", "online_search")
            discovery=request['input'].get('source_variant')=='online_search'
            source_urls = [s["url"] for s in manifest["sources"]]
            if request["input"].get("source_variant") == "online_github":
                source_urls = [url.replace('https://raw.githubusercontent.com/fastapi/fastapi/','https://github.com/fastapi/fastapi/blob/') for url in source_urls]
            agent = GPTResearcher(query=request["input"]["task"], report_type="research_report",
                report_source="web" if online else "langchain_documents", documents=None if online else corpus,
                source_urls=source_urls if online and not discovery else None, query_domains=['fastapi.tiangolo.com'] if discovery else None, config_path=str(path),
                research_observer=observe, verbose=False)
            from integrations.external.instrumentation import research_session, begin, finish, compact
            async with research_session(agent):
                await asyncio.wait_for(agent.conduct_research(), 180)
                context = json.dumps(agent.context, ensure_ascii=False)
                context_span = begin(recorder, "retrieval.context_assembled", "component", {"input": compact({"source_variant":request["input"].get("source_variant","fixed_documents")})})
                recorder.retrieval.extend(s["url"] for s in manifest["sources"] if s["url"] in context and s["url"] not in recorder.retrieval)
                finish(context_span, output=compact(agent.context))
                (attempt / "research-context.json").write_text(context, encoding="utf-8")
                answer = await asyncio.wait_for(agent.write_report(), 90)
            output = {"answer": answer, "sources": agent.get_research_sources()}
            runtime = {"mode": "live_domain_search" if discovery else "live_fixed_source_urls" if online else "fixed_public_documents_real_research", "observer_events": events,
                       "context_filter": config["CONTEXT_FILTER"],
                       "source_variant": request["input"].get("source_variant","fixed_documents"),
                       "online_source_urls":source_urls if online and not discovery else [],
                       "research_worker_pool_closed":True,
                       "thinking_mode": "disabled", "output_token_limit": 6000,
                       "context_sha256": hashlib.sha256(context.encode()).hexdigest(), "context_characters": len(context),
                       "input_sources": [] if discovery else [{'url':url,'source_type':'configured_online_seed_not_fetch_confirmation'} for url in source_urls] if online else provided_sources,
                       "available_snapshot_manifest":manifest['sources'],
                       "reported_cost": agent.research_costs, "cost_basis": "upstream estimate, not provider invoice"}
        else:
            from browser_use import Agent, Browser, ChatOpenAI
            llm = ChatOpenAI(os.environ["OPENAI_MODEL"], api_key=os.environ["OPENAI_API_KEY"],
                             base_url=os.environ["OPENAI_BASE_URL"], temperature=0)
            task = request["input"]["task"]
            environment = request.get("environment", {})
            if environment.get("adapter_id") == "test.browser-save.v1":
                task = task.replace("{{environment.site_url}}", environment["site_url"])
            agent = Agent(task, llm=llm,
                browser=Browser("chromium", headless=True), workspace=attempt,
                judge=False, use_vision=False, web_search=False)
            async with agent:
                result = await agent.run(max_steps=8, timeout=120)
            from pydantic_core import to_jsonable_python
            messages = to_jsonable_python(result.messages)
            (attempt / "messages.json").write_text(json.dumps(redact_secrets(messages), ensure_ascii=False), encoding="utf-8")
            output = {"answer": result.final_result(), "status": result.status, "success_claim": result.success}
            runtime = {"mode": "real_headless_chromium", "actual_task": task, "usage": result.usage,
                       "reported_cost": result.cost_usd, "transcript_sha256": hashlib.sha256((attempt / "messages.json").read_bytes()).hexdigest(),
                       "browser_actions": "native REPL cells recorded; individual DOM actions not fully instrumented"}
    response = recorder.response(output)
    if kind == "browser" and output["status"] != "completed":
        response["status"] = "agent_failed"
    # Neither a high-level observer nor a final transcript proves all internal calls.
    response["observations_complete"] = []
    response["runtime"].update(runtime, source_revision=PINS[kind], provenance="business_framework",
                                adapter_sha256=ADAPTER_SHA256,
                                model=os.environ["OPENAI_MODEL"])
    response = redact_secrets(response)
    (attempt / "response.json").write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
    return response


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--agent", choices=PINS, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--documents", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--execution-timeout", type=float, default=270)
    args = parser.parse_args()
    sha = subprocess.check_output(["git", "-C", str(args.source), "rev-parse", "HEAD"], text=True).strip()
    if sha != PINS[args.agent]:
        raise ValueError("External checkout does not match its pin")
    configure_from_file(args.env_file)
    os.environ["OPENAI_API_KEY"] = os.environ["DASHSCOPE_API_KEY"]
    os.environ["OPENAI_BASE_URL"] = os.environ["DASHSCOPE_BASE_URL"]
    os.environ["ANONYMIZED_TELEMETRY"] = "false"
    os.environ["BROWSER_USE_AUTO_LOGIN"] = "false"
    sys.path.insert(0, str(args.source.resolve()))
    args.state.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    # SDK clients may be cached across requests. Keep their event loop alive.
    loop = asyncio.new_event_loop()
    def run_loop():
        asyncio.set_event_loop(loop)
        loop.run_forever()
    loop_thread = threading.Thread(target=run_loop, daemon=True)
    loop_thread.start()
    from integrations.external.lifecycle import ExecutionLedger, RemoteConflict
    ledger = ExecutionLedger(args.state, loop)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def reply(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def do_GET(self):
            if self.path.startswith("/executions/"):
                try:
                    record = ledger.read(self.path.rsplit("/", 1)[1])
                except ValueError:
                    return self.reply(400, {"code": "INVALID_EXECUTION_ID"})
                return self.reply(200 if record else 404, {k:v for k,v in (record or {}).items() if k != "response"})
            self.reply(200, {"agent": args.agent, "source_revision": sha, "adapter_sha256": ADAPTER_SHA256,
                             "model":os.environ['OPENAI_MODEL'],
                             "quarantined": ledger.quarantined})
        def do_POST(self):
            if self.path.startswith('/executions/') and self.path.endswith('/cancel'):
                try:
                    return self.reply(200, ledger.cancel(self.path.split('/')[2]))
                except ValueError:
                    return self.reply(400, {'code':'INVALID_EXECUTION_ID'})
            if self.path not in ("/execute", "/execute/keyword", "/execute/all-documents") or not lock.acquire(blocking=False):
                return self.reply(409, {"code": "UNAVAILABLE"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 32768:
                    return self.reply(413, {"code": "REQUEST_SIZE"})
                request = json.loads(self.rfile.read(size))
                request["_context_filter"] = "keyword" if self.path.endswith("/keyword") else "none"
                if request.get("tool_faults"):
                    return self.reply(422, {"code": "REMOTE_FAULT_INJECTION_UNSUPPORTED"})
                response = ledger.invoke(request, lambda: execute(args.agent, request, args.state, args.documents), timeout=args.execution_timeout)
                self.reply(200, response)
            except RemoteConflict:
                self.reply(409, {"code": "REMOTE_EXECUTION_NOT_SAFE_TO_REPEAT"})
            except Exception as exc:
                error = safe_error(exc)
                if isinstance(exc, ImportError):
                    error["dependency_detail"] = redact_secrets(str(exc))[:1000]
                (args.state / (uuid4().hex + "-failure.json")).write_text(json.dumps(error), encoding="utf-8")
                self.reply(200, {"status": "agent_failed", "output": {"error": error}, "observations_complete": []})
            finally:
                lock.release()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
