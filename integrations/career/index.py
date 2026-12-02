"""Build a bounded real vector + BM25 index from the fixed public snapshots."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path

from integrations.career.configuration import configure_from_file
from integrations.career.evidence import Evidence, safe_error
from integrations.career.service import load_source, observed_classes


def build(source, state, plan_only=False, max_chunks=128):
    _, _, Rag, Config = observed_classes(load_source(source))
    root = Path(state).resolve()
    manifest = json.loads((root / "sources.json").read_text(encoding="utf-8"))
    paths = []
    for row in manifest["sources"]:
        path = (root / "documents" / row["file"]).resolve()
        if path.parent != (root / "documents").resolve() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
            raise ValueError("Public source snapshot changed")
        paths.append(path)
    rag = Rag(Config(docs_dir=root / "documents", chroma_dir=root / "chroma", bm25_dir=root / "bm25",
                     upload_dir=root / "uploads", resume_upload_dir=root / "resume_uploads", job_upload_dir=root / "job_uploads",
                     history_path=root / "index-history.jsonl", collection_name="acceptance"))
    documents = [document for path in paths for document in rag._load_document(path)]
    count = len(rag._split_documents(documents))
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "status": "planned",
              "data_type": "real_public_data", "chunks": count, "max_chunks": max_chunks,
              "embedding_model": os.environ.get("OPENAI_EMBEDDING_MODEL"),
              "estimated_embedding_requests": math.ceil(count / 8), "cost": None,
              "source_manifest_sha256": hashlib.sha256((root / "sources.json").read_bytes()).hexdigest()}
    if plan_only:
        return report
    if not 0 < count <= max_chunks:
        raise ValueError("Index plan exceeds the declared chunk budget")
    if (root / "index.json").exists() or any(path.exists() and any(path.iterdir())
            for path in (root / "chroma", root / "bm25")):
        raise ValueError("Index state already exists; use a fresh snapshot root to preserve previous evidence")
    recorder = Evidence("00-" + "c" * 32 + "-" + "d" * 16 + "-01")
    recorder.max_embedding_requests = math.ceil(count / 8)
    (root / "index.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    try:
        with recorder.span("index.public_documents", "component"):
            actual = rag.ingest_paths(paths)
        report.update(status="completed", actual_chunks=actual)
    except Exception as exc:
        report.update(status="failed", error=safe_error(exc))
    report["actual_embedding_requests"] = sum(span["name"] == "retrieval.embedding" for span in recorder.spans)
    report["spans"] = recorder.spans
    (root / "index.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--plan-only", action="store_true")
    parser.add_argument("--max-chunks", type=int, default=128)
    args = parser.parse_args()
    configure_from_file(args.env_file)
    result = build(args.source, args.state, args.plan_only, args.max_chunks)
    print(json.dumps({k: v for k, v in result.items() if k != "spans"}, ensure_ascii=False))
    raise SystemExit(2 if result["status"] == "failed" else 0)
