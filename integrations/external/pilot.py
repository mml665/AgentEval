"""Separate real external Agents, common platform API; diagnostic scoring only."""
import argparse
import json
from pathlib import Path
import secrets
import os
from uuid import uuid4

import httpx
from integrations.career.pilot import Settings, create_app, Base, TestClient


def run(output, agents=("researcher", "browser"), reference_root=None, judge_env_file=None):
    from integrations.external.research_scoring import reference, evaluators
    judge_options = {}
    if judge_env_file:
        from integrations.career.configuration import configure_from_file
        configure_from_file(judge_env_file)
        judge_options = {"judge_endpoint": os.environ["DASHSCOPE_BASE_URL"].rstrip("/") + "/chat/completions",
                         "judge_model": os.environ["OPENAI_MODEL"], "judge_api_key": os.environ["DASHSCOPE_API_KEY"],
                         "judge_enable_thinking": False, "judge_max_calls": 4}
    research_reference = reference(reference_root) if reference_root else None
    root = Path(output).resolve(); root.mkdir(parents=True, exist_ok=False)
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(database_url="sqlite:///" + (root / "platform.db").as_posix(), api_token=token,
        auth_mode="legacy", execution_mode="local", http_allowlist=("127.0.0.1:9012", "127.0.0.1:9013"), **judge_options))
    Base.metadata.create_all(app.state.engine)
    before = None
    records = []
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        def post(path, body):
            response = client.post("/api/v1/" + path, json=body)
            if response.status_code >= 400:
                raise RuntimeError(f"{path}: {response.status_code}: {response.text}")
            return response.json()
        for name, port, task in [
            ("researcher", 9012, "Using only supplied official documents, summarize FastAPI dependency injection and deployment requirements. Cite source URLs. Clearly mark anything not supported by those documents."),
            ("browser", 9013, "Open {{environment.site_url}} in the browser. Click Save fastapi-features.md. Read the resulting confirmation and report it. Use actual browser interactions.")]:
            if name not in agents:
                continue
            project = post("projects", {"name": name + " real isolated diagnostic"})
            agent = post("agents", {"project_id": project["id"], "name": name, "adapter_type": "http"})
            version = post(f"agents/{agent['id']}/versions", {"version": "pinned-1", "configuration": {
                "endpoint": f"http://127.0.0.1:{port}/execute"}, "effects": "unknown", "capabilities": []})
            benchmark = post("benchmarks", {"project_id": project["id"], "name": "diagnostic"})
            dataset = post(f"benchmarks/{benchmark['id']}/versions", {"version": "development-1", "cases": [
                {"case_key": name + "-first", "input": {"task": task}, "assertions": ({"state": {"checks": [{"path": "/saved", "expected": ["fastapi-features.md"]}, {"path": "/written_documents", "expected": ["fastapi-features.md"]}]}} if name == "browser" else {}),
                 "tags": ["real_public_documents" if name == "researcher" else "constructed_controlled_site"],
                 **({"assertions": {"research_reference": research_reference}} if name == "researcher" and research_reference else {})}]})
            profile = post("profile-versions", {"project_id": project["id"], "name": "Browser business state" if name == "browser" else "Research facts and citation support (uncalibrated)" if judge_options else "Research protocol only; business unknown", "version": "3",
                **({"environment": {"adapter_id": "test.browser-save.v1"}} if name == "browser" else {}),
                "evaluators": [{"instance_id": "nonempty_output_only", "id": "json_schema", "required": name == "researcher" and not judge_options, "config": {
                    "actual_path": "/output/answer", "schema": {"type": "string", "minLength": 10}}}] + ([{"instance_id": "saved_state", "id": "state_assertion"}] if name == "browser" else evaluators() if judge_options else []),
                "execution": {"timeout_seconds": 300, "max_concurrency": 1, "max_retries": 0}})
            result = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": dataset["id"], "profile_version_id": profile["id"]})
            report = client.get(f"/api/v1/evaluations/{result['id']}/report").json()
            evidence = [client.get(f"/api/v1/executions/{t['execution_id']}").json() for t in report["trials"]]
            scores = client.get(f"/api/v1/evaluations/{result['id']}/results").json()["items"]
            business_scores = [s["result"] for s in scores if s["result"]["instance_id"] in ("saved_state", "research_facts", "citation_support")]
            business = "failed" if any(s["passed"] is False for s in business_scores) else "passed" if business_scores and all(s["grading_status"] == "scored" and s["passed"] for s in business_scores) else "unknown"
            protocol = next((s["result"] for s in scores if s["result"]["instance_id"] == "nonempty_output_only"), None)
            records.append({"agent": name, "run": result, "report": report, "executions": evidence,
                "assessment": {"execution": report["execution_counts"], "protocol": protocol,
                    "business": business, "business_results": business_scores,
                    "business_basis": "independent saved_state" if name == "browser" else "reference-grounded facts and citation support Judge; not human calibrated" if judge_options else "protocol only; business not assessed",
                    "release": "blocked" if business == "failed" else "insufficient",
                    "release_reason": "Required business scoring failed; development diagnostics, not an accepted production release gate" if business == "failed" else "Development diagnostics lack independently reviewed frozen acceptance labels"}})
            (root / (name + ".json")).write_text(json.dumps(records[-1], ensure_ascii=False, indent=2), encoding="utf-8")
    after = None
    browser = next((r for r in records if r["agent"] == "browser"), None)
    state_evidence = browser["executions"][0].get("environment_evidence") if browser else None
    result = {"experiments": records, "browser_independent_state": {"before": before, "after": (state_evidence or {}).get("state"),
        "saved_verified": browser["assessment"]["business"] == "passed" if browser else None,
        "evidence": state_evidence, "note": "Authoritative state participates in the saved_state evaluator, with snapshot persisted before reset."},
        "limits": ["Output presence is not factual correctness", "No independent human labels or full four-grain coverage",
                   "Controlled document-save site is not a Career jobs frontend", "Research online exploration not exercised"]}
    (root / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"agents": [(r["agent"], r["report"]["counts"]) for r in records],
                      "browser_saved_verified": result["browser_independent_state"]["saved_verified"]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output", required=True)
    parser.add_argument("--agents", nargs="+", choices=["researcher", "browser"], default=["researcher", "browser"])
    parser.add_argument("--reference-root", type=Path)
    parser.add_argument("--judge-env-file", type=Path)
    args = parser.parse_args()
    run(args.output, args.agents, args.reference_root, args.judge_env_file)
