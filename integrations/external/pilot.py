"""Separate real external Agents, common platform API; diagnostic scoring only."""
import argparse
import json
from pathlib import Path
import secrets
from uuid import uuid4

import httpx
from integrations.career.pilot import Settings, create_app, Base, TestClient


def run(output, agents=("researcher", "browser")):
    root = Path(output).resolve(); root.mkdir(parents=True, exist_ok=False)
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(database_url="sqlite:///" + (root / "platform.db").as_posix(), api_token=token,
        auth_mode="legacy", execution_mode="local", http_allowlist=("127.0.0.1:9012", "127.0.0.1:9013")))
    Base.metadata.create_all(app.state.engine)
    before = None
    records = []
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        def post(path, body):
            return client.post("/api/v1/" + path, json=body).raise_for_status().json()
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
                 "tags": ["real_public_documents" if name == "researcher" else "constructed_controlled_site"]}]})
            profile = post("profile-versions", {"project_id": project["id"], "name": "Browser business state" if name == "browser" else "Research protocol diagnostic only", "version": "2",
                **({"environment": {"adapter_id": "test.browser-save.v1"}} if name == "browser" else {}),
                "evaluators": [{"instance_id": "nonempty_output_only", "id": "json_schema", "required": name != "browser", "config": {
                    "actual_path": "/output/answer", "schema": {"type": "string", "minLength": 10}}}] + ([{"instance_id": "saved_state", "id": "state_assertion"}] if name == "browser" else []),
                "execution": {"timeout_seconds": 300, "max_concurrency": 1, "max_retries": 0}})
            result = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": dataset["id"], "profile_version_id": profile["id"]})
            report = client.get(f"/api/v1/evaluations/{result['id']}/report").json()
            evidence = [client.get(f"/api/v1/executions/{t['execution_id']}").json() for t in report["trials"]]
            scores = client.get(f"/api/v1/evaluations/{result['id']}/results").json()["items"]
            state_score = next((s["result"] for s in scores if s["result"]["instance_id"] == "saved_state"), None)
            business = ("passed" if state_score["passed"] else "failed") if state_score and state_score["grading_status"] == "scored" else "unknown"
            protocol = next((s["result"] for s in scores if s["result"]["instance_id"] == "nonempty_output_only"), None)
            records.append({"agent": name, "run": result, "report": report, "executions": evidence,
                "assessment": {"execution": report["execution_counts"], "protocol": protocol,
                    "business": business, "business_basis": "independent saved_state" if name == "browser" else "fact and citation support evaluation not yet implemented",
                    "release": "blocked" if business == "failed" else "insufficient",
                    "release_reason": "Development diagnostics lack independently reviewed frozen acceptance labels"}})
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
    args = parser.parse_args()
    run(args.output, args.agents)
