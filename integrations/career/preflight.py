"""Three bounded provider requests. Failures are evidence, never a passing fallback."""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import sys
import time

from integrations.career.evidence import Evidence, safe_error
from integrations.career.service import REVISION, load_source, observed_classes


def run(source, on_check=None):
    _, _, Rag, Config = observed_classes(load_source(source))
    from rag_agent import dashscope_api_key, DEFAULT_CHAT_MODEL, DEFAULT_EMBEDDING_MODEL
    report = {"kind": "real_provider_preflight", "created_at": datetime.now(timezone.utc).isoformat(),
              "source_revision": REVISION, "credential_present": bool(dashscope_api_key()),
              "model": os.getenv("OPENAI_MODEL", DEFAULT_CHAT_MODEL),
              "embedding_model": os.getenv("OPENAI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL),
              "rerank_model": os.getenv("DASHSCOPE_RERANK_MODEL", "qwen3-vl-rerank"),
              "python": platform.python_version(), "budget": {"chat_requests": 1, "embedding_requests": 1,
              "rerank_requests": 1, "automatic_retries": 0, "max_chat_output_tokens": 1500, "monetary_cost": None,
              "cost_note": "No verified provider price or invoice supplied; do not infer zero cost."},
              "dependencies": {}, "checks": []}
    for name in ("langchain-core", "langchain-openai", "langchain-chroma", "chromadb", "rank-bm25", "jieba"):
        report["dependencies"][name] = importlib.metadata.version(name)
    rag = Rag(Config())
    recorder = Evidence("00-" + "a" * 32 + "-" + "b" * 16 + "-01")
    operations = [("embedding", lambda: rag._embeddings().embed_query("FastAPI is a Python web framework.")),
                  ("chat", lambda: rag._llm().invoke("Reply with OK only.")),
                  ("rerank", lambda: rag._dashscope_rerank("FastAPI", ["FastAPI web framework", "SQLite database"]))]
    for name, operation in operations:
        started = time.monotonic()
        row = {"name": name, "status": "not_run"}
        if name == "embedding" and "rerank" in report["embedding_model"].lower():
            row.update(status="blocked", reason="RERANK_MODEL_CANNOT_GENERATE_EMBEDDINGS")
        elif not report["credential_present"]:
            row.update(status="blocked", reason="MODEL_CREDENTIAL_MISSING")
        else:
            try:
                with recorder.span("preflight." + name, "component"):
                    value = operation()
                row["status"] = "ok"
                if name == "chat":
                    row["usage"] = value.usage_metadata
                elif name == "embedding":
                    row["dimension"] = len(value)
                else:
                    row["result_count"] = len(value)
                    if recorder.component_requests:
                        row["provider_request"] = recorder.component_requests[-1]
            except Exception as exc:
                row.update(status="failed", error=safe_error(exc))
        row["elapsed_seconds"] = round(time.monotonic() - started, 3)
        report["checks"].append(row)
        if on_check:
            on_check(report)
    report["ready_for_live_pilot"] = all(c["status"] == "ok" for c in report["checks"])
    report["acceptance"] = {"integration": "insufficient_evidence", "evaluation_validity": "not_run",
                            "business_threshold": "not_run"}
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", help="Explicit pilot chat model override; does not edit the business .env")
    args = parser.parse_args()
    # Match the service's credential/config allowlist. Never persist dotenv content.
    from integrations.career.configuration import configure_from_file
    configure_from_file(args.env_file)
    if args.model:
        os.environ["OPENAI_MODEL"] = args.model
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # Reserve before network requests. A reused filename must never spend again.
    with args.output.open("x", encoding="utf-8") as stream:
        def checkpoint(value):
            stream.seek(0)
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
        checkpoint({"kind": "real_provider_preflight", "status": "starting"})
        try:
            report = run(args.source, on_check=checkpoint)
        except Exception as exc:
            checkpoint({"kind": "real_provider_preflight", "status": "setup_failed", "error": safe_error(exc)})
            raise
        checkpoint(report)
    print(json.dumps({"report": str(args.output), "ready_for_live_pilot": report["ready_for_live_pilot"],
                      "checks": report["checks"]}, ensure_ascii=False))
    return 0 if report["ready_for_live_pilot"] else 2


if __name__ == "__main__":
    sys.exit(main())
