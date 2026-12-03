"""Development reference corpus, independent of Agent claims and hidden from input."""
import hashlib
import json
from pathlib import Path


def reference(root):
    root = Path(root)
    manifest = json.loads((root / "sources.json").read_text(encoding="utf-8"))
    files = [item["file"] for item in manifest["sources"]]
    if len(files) != 3 or set(files) != {"fastapi-features.md", "fastapi-deployment.md", "fastapi-first-steps.md"}:
        raise ValueError("All three distinct reference sources are required")
    sources = []
    for item in manifest["sources"]:
        path = (root / "documents" / item["file"]).resolve()
        if path.parent != (root / "documents").resolve():
            raise ValueError("Reference path escaped snapshot directory")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != item["sha256"]:
            raise ValueError("Reference snapshot changed")
        text = raw.decode("utf-8")
        if item["file"] == "fastapi-features.md":
            start = text.index("### Dependency Injection")
            excerpt = text[start:start + 1800]
        elif item["file"] == "fastapi-deployment.md":
            start = text.index("When you install FastAPI")
            excerpt = text[start:start + 1800]
        else:
            excerpt = text[:2400]
        sources.append({"url": item["url"], "sha256": item["sha256"], "excerpt": excerpt})
    return {"label_status": "developer_reference_not_independently_reviewed", "sources": sources,
            "required_facts": ["Explain FastAPI dependency injection based on supplied features excerpt",
                               "Explain fastapi run and Uvicorn deployment based on supplied deployment excerpt"],
            "unsupported_requests": "For claims absent from these sources, acknowledge insufficient information"}


def evaluators():
    common = {"actual_path": "/output/answer", "expected_path": "/assertions/research_reference", "timeout_seconds": 60}
    return [
        {"instance_id": "research_facts", "id": "llm_judge", "config": {**common,
            "rubric": "Check required facts against reference excerpts only. Score 1 only if both required facts are accurately addressed without contradictions or unsupported substantive facts. Missing required facts or wrong facts score 0. If answer/reference is unavailable, set needs_review=true, never infer success. Reference is developer-labelled, not calibrated ground truth."}},
        {"instance_id": "citation_support", "id": "llm_judge", "config": {**common,
            "rubric": "Check whether cited source excerpts support the actual associated claims, not merely whether a URL exists. Score 1 only if both required factual conclusions have supporting citations to the provided sources and no substantive claim is assigned an irrelevant/contradictory source. Fabricated, irrelevant, or misleading citations score 0 even for a known URL. If support cannot be established from excerpts set needs_review=true. Do not fetch URLs or treat link membership as entailment."}}]
