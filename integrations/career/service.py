"""Run as a separate local HTTP service in Career's own Python environment.

CAREER_SOURCE must point to the pinned clean checkout. No fixture_tools, replay,
production profile or production database is loaded by this bridge.
"""
import argparse
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from integrations.career.evidence import CURRENT, Evidence, redact_secrets, safe_error

REVISION = "e91502199a4b37d369dcf7693b9b4cabe3c2901e"


def git(source, *args):
    return subprocess.check_output(["git", "-C", str(source), *args], text=True).strip()


def load_source(source):
    source = Path(source).resolve(strict=True)
    if git(source, "rev-parse", "HEAD") != REVISION or git(source, "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Career checkout must be clean and match the acceptance revision")
    sys.path.insert(0, str(source))
    from agent import CareerAgent
    from career_store import CareerStore
    from rag_agent import RagAssistant, RagConfig
    return CareerAgent, CareerStore, RagAssistant, RagConfig


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_input: str = Field(min_length=1, max_length=8000)
    routing_mode: str = Field(default="llm_autonomy", pattern="^(llm_autonomy|deterministic_first)$")
    max_iterations: int = Field(default=3, ge=1, le=4)
    retrieval_mode: str = Field(default="hybrid_live", pattern="^(hybrid_live|bm25_only_control)$")
    fixture_id: str = Field(default="empty", pattern="^(empty|confirmed|unverified)$")


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str
    trial_id: str
    execution_id: str
    session_id: str
    case_key: str
    input: TaskInput
    traceparent: str
    trace_enabled: bool = True
    tool_faults: list = Field(default_factory=list)

    @field_validator("traceparent")
    @classmethod
    def valid_trace(cls, value):
        Evidence(value)
        return value


class RetrievalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=2000)
    k: int = Field(default=3, ge=1, le=10)


class ComponentRequest(Request):
    input: RetrievalInput


class LLM:
    def __init__(self, inner):
        self.inner = inner

    def invoke(self, *args, **kwargs):
        recorder = CURRENT.get()
        if recorder is None:
            return self.inner.invoke(*args, **kwargs)
        if len(recorder.requests) >= 8:
            raise RuntimeError("Per-attempt model request limit reached")
        with recorder.span("model.request", "llm", **{"gen_ai.request.model": self.inner.model_name}) as span:
            request = {"span_id": span["span_id"], "model": self.inner.model_name, "status": "started",
                       "temperature": 0, "max_output_tokens": 1500, "automatic_retries": 0}
            recorder.requests.append(request)
            try:
                response = self.inner.invoke(*args, **kwargs)
            except Exception as exc:
                request.update(status="error", error=safe_error(exc))
                raise
            request.update(status="ok", response_id=response.id, usage=response.usage_metadata)
            request["tool_calls"] = [{"id": call.get("id"), "name": call.get("name")}
                                     for call in response.tool_calls]
            for key in ("input_tokens", "output_tokens"):
                value = (response.usage_metadata or {}).get(key)
                if type(value) is int:
                    span["attributes"]["gen_ai.usage." + key] = value
            return response


def observed_classes(classes):
    CareerAgent, CareerStore, RagAssistant, RagConfig = classes

    def llm():
        from langchain_openai import ChatOpenAI
        from rag_agent import dashscope_api_key, dashscope_base_url, DEFAULT_CHAT_MODEL
        return LLM(ChatOpenAI(api_key=dashscope_api_key(), base_url=dashscope_base_url(),
                             model=os.getenv("OPENAI_MODEL", DEFAULT_CHAT_MODEL), temperature=0,
                             timeout=30, max_retries=0, max_tokens=1500))

    class Rag(RagAssistant):
        def _llm(self):
            return llm()

        def _load_bm25_index(self):
            original = super()._load_bm25_index()
            class Index:
                def __getattr__(self, name):
                    return getattr(original, name)
                def search(self, *args, **kwargs):
                    recorder = CURRENT.get()
                    if recorder is None:
                        return original.search(*args, **kwargs)
                    with recorder.span("retrieval.bm25", "component"):
                        return original.search(*args, **kwargs)
            return Index()

        def _vectorstore(self):
            original = super()._vectorstore()
            class Store:
                def __getattr__(self, name):
                    return getattr(original, name)
                def similarity_search_with_relevance_scores(self, *args, **kwargs):
                    recorder = CURRENT.get()
                    if recorder is None:
                        return original.similarity_search_with_relevance_scores(*args, **kwargs)
                    with recorder.span("retrieval.vector", "component"):
                        return original.similarity_search_with_relevance_scores(*args, **kwargs)
            return Store()

        def _embeddings(self):
            from rag_agent import DashScopeMultimodalEmbeddings
            class Embeddings(DashScopeMultimodalEmbeddings):
                def _embed_batch(self, texts):
                    recorder = CURRENT.get()
                    if recorder is None:
                        return super()._embed_batch(texts)
                    maximum = getattr(recorder, "max_embedding_requests", 100)
                    if sum(span["name"] == "retrieval.embedding" for span in recorder.spans) >= maximum:
                        raise RuntimeError("Embedding request budget exhausted")
                    with recorder.span("retrieval.embedding", "component", **{"gen_ai.request.model": self.model}):
                        return super()._embed_batch(texts)
            original = super()._embeddings()
            return Embeddings(api_key=original.api_key, model=original.model, endpoint=original.endpoint,
                              dimension=original.dimension, timeout=30, batch_size=original.batch_size)

        def _retrieve(self, *args, **kwargs):
            recorder = CURRENT.get()
            if getattr(self, "bm25_control", False):
                from bm25_index import BM25Index
                query = args[0] if args else kwargs["question"]
                k = args[1] if len(args) > 1 else kwargs.get("top_k")
                index = BM25Index()
                index.build(public_documents(self.config.docs_dir.parent))
                if recorder is None:
                    return index.search(query, top_k=k or self.config.top_k)
                with recorder.span("retrieval.bm25_only_control", "component"):
                    results = index.search(query, top_k=k or self.config.top_k)
                    recorder.retrieval.extend(doc.metadata["source"] for doc, _ in results)
                    return results
            if recorder is None:
                return super()._retrieve(*args, **kwargs)
            if getattr(self, "require_index", False):
                marker = self.config.docs_dir.parent / "index.json"
                if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")).get("status") != "completed":
                    raise RuntimeError("A completed real vector/BM25 index is required")
            with recorder.span("retrieval.hybrid", "component"):
                results = super()._retrieve(*args, **kwargs)
                recorder.retrieval.extend(doc.metadata.get("source", "unknown") for doc, _ in results)
                return results

        def _dashscope_rerank(self, *args, **kwargs):
            from integrations.career.provider import rerank
            recorder = CURRENT.get()
            if recorder is None:
                return rerank(*args, **kwargs)[0]
            with recorder.span("retrieval.rerank", "component",
                               **{"gen_ai.request.model": os.getenv("DASHSCOPE_RERANK_MODEL", "qwen3-vl-rerank")}) as span:
                try:
                    rows, metadata = rerank(*args, **kwargs)
                    span["attributes"]["provider.request_id"] = metadata.get("request_id") or "unavailable"
                    recorder.component_requests.append({"span_id": span["span_id"], "kind": "rerank", **metadata})
                    return rows
                except Exception as exc:
                    recorder.fallbacks.append({"component": "rerank", "error": safe_error(exc),
                                               "fallback": "upstream_candidate_order"})
                    raise

        def search(self, *args, **kwargs):
            recorder = CURRENT.get()
            if recorder is None:
                return super().search(*args, **kwargs)
            with recorder.span("retrieval.search", "component"):
                results = super().search(*args, **kwargs)
                recorder.retrieval.extend(item["source"] for item in results)
                return results

    class Agent(CareerAgent):
        def _get_llm(self):
            return llm()

        def _execute_tool(self, tool_name, tool_args):
            recorder = CURRENT.get()
            with recorder.span(tool_name, "tool") as span:
                recorder.steps.append(tool_name)
                call_id = next((call["id"] for req in reversed(recorder.requests)
                                for call in req.get("tool_calls", [])
                                if call["name"] == tool_name and call["id"]
                                and call["id"] not in {c["call_id"] for c in recorder.calls}), None)
                call = {"call_id": call_id or "program-" + uuid4().hex,
                        "name": tool_name, "arguments": tool_args, "span_id": span["span_id"],
                        "start_ns": span["start_ns"], "selection_origin": "model" if call_id else "program"}
                if call_id:
                    call["model_request_span_id"] = next(req["span_id"] for req in reversed(recorder.requests)
                        if any(c["id"] == call_id for c in req.get("tool_calls", [])))
                span["attributes"].update({"tool.call_id": call["call_id"], "selection.origin": call["selection_origin"]})
                recorder.calls.append(call)
                try:
                    output = super()._execute_tool(tool_name, tool_args)
                    error = self._tool_error_message(output)
                    call.update(output=output, status="error" if error else "ok")
                    if error:
                        # Upstream tools stringify exceptions. Keep the observed output as evidence.
                        span["status"] = "error"
                        call["error"] = "upstream_tool_error"
                    return output
                except Exception:
                    call.update(status="error", error="bridge_tool_exception")
                    raise
                finally:
                    import time
                    call["end_ns"] = time.time_ns()

    return Agent, CareerStore, Rag, RagConfig


def public_documents(root):
    from langchain_core.documents import Document
    root = Path(root)
    manifest_file = root / "sources.json"
    if not manifest_file.is_file():
        raise HTTPException(409, "Public source snapshots have not been collected")
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    documents = []
    for source in manifest["sources"]:
        filename = source["file"]
        path = (root / "documents" / filename).resolve()
        if path.parent != (root / "documents").resolve() or not path.is_file():
            raise HTTPException(409, "Invalid snapshot path")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != source["sha256"]:
            raise HTTPException(409, "Public source snapshot changed")
        documents.append(Document(page_content=raw.decode("utf-8"), metadata={"source": filename, **source}))
    return documents


def create_app(source=None, state=None):
    source = source or os.environ["CAREER_SOURCE"]
    root = Path(state or os.environ["CAREER_STATE_ROOT"]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    Agent, Store, Rag, Config = observed_classes(load_source(source))
    config = Config(docs_dir=root / "documents", chroma_dir=root / "chroma", bm25_dir=root / "bm25",
                    resume_upload_dir=root / "resume_uploads", job_upload_dir=root / "job_uploads",
                    upload_dir=root / "uploads", history_path=root / "history.jsonl", collection_name="acceptance")
    lock = Lock()
    bridge_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in Path(__file__).parent.glob("*.py")}
    app = FastAPI(title="Career acceptance bridge", docs_url=None, redoc_url=None)

    @app.post("/retrieve")
    def retrieve(value: RetrievalInput, normalize: bool = False):
        # Independent execution of the upstream BM25 component, without an Agent run.
        from bm25_index import BM25Index
        documents = public_documents(root)
        metadata = {doc.metadata["source"]: doc.metadata for doc in documents}
        class NormalizedBM25(BM25Index):
            @staticmethod
            def _tokenize(text):
                return BM25Index._tokenize(text.casefold())
        index = NormalizedBM25() if normalize else BM25Index()
        index.build(documents)
        results = index.search(value.query, top_k=value.k)
        return {"documents": [{"id": doc.metadata["source"], "text": doc.page_content,
                "score": score, "metadata": metadata[doc.metadata["source"]]} for doc, score in results],
                "runtime": {"component": "career.BM25Index", "mode": "bm25_only_control",
                            "source_revision": REVISION, "independent_invocation": True,
                            "token_normalization": "casefold" if normalize else "upstream"}}

    def component(request, normalize):
        if request.tool_faults:
            raise HTTPException(422, "Remote tool fault injection is not implemented")
        recorder = Evidence(request.traceparent)
        with recorder.span("career.BM25Index.search", "component", **{"normalization": normalize}):
            result = retrieve(request.input, normalize)
        recorder.retrieval = [doc["id"] for doc in result["documents"]]
        response = recorder.response({"documents": result["documents"]})
        response["observations_complete"] = ["retrieval_results"]
        response["runtime"].update(result["runtime"])
        return response

    @app.post("/component/baseline")
    def component_baseline(request: ComponentRequest):
        return component(request, False)

    @app.post("/component/casefold")
    def component_casefold(request: ComponentRequest):
        return component(request, True)

    @app.post("/component/hybrid")
    def component_hybrid(request: ComponentRequest):
        if request.tool_faults:
            raise HTTPException(422, "Remote tool fault injection is not implemented")
        recorder = Evidence(request.traceparent)
        rag = Rag(config)
        rag.require_index = True
        with recorder.span("component.hybrid.search", "component"):
            items = rag.search(request.input.query, top_k=request.input.k)
        documents = []
        seen = set()
        for item in items:
            name = Path(item["source"]).name
            if name not in seen:
                seen.add(name)
                documents.append({"id": name, "text": item["content"], "score": item["score"]})
        recorder.retrieval = [item["id"] for item in documents]
        response = recorder.response({"documents": documents})
        response["observations_complete"] = ["retrieval_results"]
        response["runtime"].update(mode="hybrid_live", retrieval_unit="source_document",
            upstream_chunks=len(items), source_revision=REVISION,
            observed_retrieval_stages=[{"stage": span["name"], "status": span["status"]}
                for span in recorder.spans if span["name"].startswith("retrieval.")])
        return response

    @app.get("/health")
    def health():
        from rag_agent import DEFAULT_CHAT_MODEL
        return {"source_revision": REVISION, "tools": "live_tools", "production_data_loaded": False,
                "bridge_files_sha256": bridge_hashes, "model": os.getenv("OPENAI_MODEL", DEFAULT_CHAT_MODEL)}

    @app.post("/execute")
    def execute(request: Request):
        if request.tool_faults:
            raise HTTPException(422, "Remote tool fault injection is not implemented")
        if not lock.acquire(blocking=False):
            raise HTTPException(429, "This pilot bridge permits one execution at a time")
        try:
            recorder = Evidence(request.traceparent)
            # Caller identifiers never become paths. Every request gets a fresh database.
            trial_root = root / "attempts" / uuid4().hex
            trial_root.mkdir(parents=True)
            store = Store(data_dir=trial_root, db_path=trial_root / "career.db")
            job_id = "job-does-not-exist"
            if request.input.fixture_id != "empty":
                store.save_candidate_profile(name="Synthetic acceptance applicant", target_role="Python Engineer", city="Shanghai")
                store.add_profile_evidence(category="skill", content="Python FastAPI", verified=request.input.fixture_id == "confirmed")
                store.add_profile_evidence(category="skill", content="Java", verified=False)
                job_id = store.add_job_posting(company="Synthetic Example", title="Python Engineer", location="Shanghai", raw_description="Python FastAPI PostgreSQL", required_skills=["Python", "FastAPI"]).job_id
            rag = Rag(replace(config, history_path=trial_root / "history.jsonl"))
            rag.bm25_control = request.input.retrieval_mode == "bm25_only_control"
            rag.require_index = True
            actual_task = request.input.user_input.replace("{{fixture.job_id}}", job_id)
            with recorder.span("career.run", "workflow", **{"run.id": request.run_id,
                    "trial.id": request.trial_id, "execution.id": request.execution_id,
                    "case.key": request.case_key, "routing.mode": request.input.routing_mode}):
                result = Agent(rag, store).run(actual_task,
                    max_iterations=request.input.max_iterations,
                    context={"disable_deterministic_policy": request.input.routing_mode == "llm_autonomy"})
            output = {"answer": result.answer, "success": result.success}
            # Do not export provider exception text from upstream answer/error fields.
            if not result.success and recorder.requests and recorder.requests[-1]["status"] == "error":
                output["answer"] = "Model provider request failed; inspect runtime.model_requests."
            response = recorder.response(output, status="ok" if result.success else "agent_failed")
            retrieval = [span for span in recorder.spans if span["name"] in ("retrieval.hybrid", "retrieval.bm25_only_control")]
            response["runtime"].update(actual_task=actual_task, source_revision=REVISION, routing_mode=request.input.routing_mode,
                                       model=os.environ.get('OPENAI_MODEL','unknown'),
                                       tool_mode="live_tools", configured_retrieval_mode=request.input.retrieval_mode,
                                       retrieval_mode="not_invoked" if not retrieval else request.input.retrieval_mode,
                                       observed_retrieval_stages=[{"stage": span["name"], "status": span["status"]}
                                           for span in recorder.spans if span["name"].startswith("retrieval.")],
                                       state_isolation="fresh_sqlite_per_request")
            path = trial_root / "evidence.json"
            response = redact_secrets(response)
            path.write_text(json.dumps(response, ensure_ascii=False, indent=2), encoding="utf-8")
            return response
        finally:
            lock.release()

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--port", type=int, default=9011)
    parser.add_argument("--model", help="Pilot-only chat model override")
    args = parser.parse_args()
    if args.env_file:
        from integrations.career.configuration import configure_from_file
        configure_from_file(args.env_file)
    if args.model:
        os.environ["OPENAI_MODEL"] = args.model
    import uvicorn
    uvicorn.run(create_app(args.source, args.state), host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
