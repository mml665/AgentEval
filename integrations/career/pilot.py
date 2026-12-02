"""Run a bounded diagnostic against an independently deployed Career service.

The platform uses an isolated database. Synthetic workflow cases and public-doc
component cases stay in different benchmarks. This is not full business acceptance.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from agenteval.api import create_app
from agenteval.config import Settings
from agenteval.db import Base

from integrations.career.service import REVISION


def run(endpoint, output, include_model=False, hybrid=False):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    parsed = urlsplit(endpoint)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or not parsed.port or parsed.path not in ("", "/"):
        raise ValueError("Pilot service must be an explicit loopback HTTP host:port")
    with httpx.Client(trust_env=False, timeout=5) as http:
        health = http.get(endpoint + "/health")
        health.raise_for_status()
        if health.json().get("source_revision") != REVISION:
            raise ValueError("The running Career revision differs from the acceptance pin")
        hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in Path(__file__).parent.glob("*.py")}
        if health.json().get("bridge_files_sha256") != hashes:
            raise ValueError("Restart the bridge: running adapter files do not match this checkout")
    token = secrets.token_urlsafe(32)
    settings = Settings(database_url="sqlite:///" + (output / "platform.db").as_posix(), api_token=token,
                        http_allowlist=(parsed.netloc,), environment_root=str(output / "environments"))
    app = create_app(settings)
    Base.metadata.create_all(app.state.engine)
    started = time.monotonic()
    records, rows = [], []
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        def post(path, value):
            response = client.post("/api/v1/" + path, json=value)
            response.raise_for_status()
            return response.json()

        project = post("projects", {"name": "Career diagnostic (not business acceptance)"})
        pid = project["id"]

        def evaluate(name, suffix, cases, evaluators, capabilities):
            agent = post("agents", {"project_id": pid, "name": name, "adapter_type": "http"})
            version = post(f"agents/{agent['id']}/versions", {"version": "pilot-1", "configuration": {
                "endpoint": endpoint + suffix}, "effects": "read_only" if suffix.startswith("/component/") else "unknown",
                "capabilities": capabilities})
            benchmark = post("benchmarks", {"project_id": pid, "name": name})
            dataset = post(f"benchmarks/{benchmark['id']}/versions", {"version": "dev-1", "cases": cases})
            profile = post("profile-versions", {"project_id": pid, "name": name, "version": "dev-1",
                "evaluators": evaluators, "execution": {"max_concurrency": 1, "max_retries": 0,
                "timeout_seconds": 150}, "gate": {"min_success_rate": 1}})
            evaluation = post("evaluations", {"agent_version_id": version["id"],
                "benchmark_version_id": dataset["id"], "profile_version_id": profile["id"]})
            report = client.get(f"/api/v1/evaluations/{evaluation['id']}/report").json()
            result = client.get(f"/api/v1/evaluations/{evaluation['id']}/results").json()
            traces = []
            for trial in report["trials"]:
                execution = client.get(f"/api/v1/executions/{trial['execution_id']}").json()
                trace = client.get(f"/api/v1/traces/{execution['trace_id']}").json()
                traces.append({"trial": trial, "execution": execution, "trace": trace})
                rows.append({"experiment": name, "case_key": trial["case_key"], "trial_id": trial["trial_id"],
                    "execution_id": trial["execution_id"], "verdict": trial["verdict"],
                    "data_type": cases[0]["tags"][0], "split": "development", "human_review": "pending"})
            record = {"experiment": name, "run": evaluation, "benchmark": {"version": "dev-1", "cases": cases},
                      "profile": profile, "report": report, "results": result, "evidence": traces}
            records.append(record)
            return record, agent, dataset, profile

        workflow_cases = []
        for mode in (["deterministic_first", "llm_autonomy"] if include_model else ["deterministic_first"]):
            workflow_cases.append({"case_key": "empty-jobs-" + mode,
                "input": {"user_input": "列出所有岗位", "routing_mode": mode, "max_iterations": 3},
                "assertions": {"tools": {"required": ["list_jobs"], "allowed": ["list_jobs"]},
                    "tool_calls": [{"call_id": "expected-list", "name": "list_jobs", "expected_arguments": {},
                                    "expected_output": "暂无保存的岗位信息。"}],
                    "trajectory": {"required_steps": ["list_jobs"], "max_identical_tool_calls": 1}},
                "tags": ["constructed_test_data", "empty_state", mode]})
        evaluate("workflow-protocol", "/execute", workflow_cases, [
            {"instance_id": "empty_answer", "id": "json_schema", "config": {"actual_path": "/output/answer",
                "schema": {"type": "string", "pattern": "暂无|没有|未.*岗位|无.*岗位|尚未"}}},
            {"instance_id": "sequence", "id": "trajectory"},
            {"instance_id": "selection", "id": "tool_selection"},
            {"instance_id": "individual_call", "id": "tool_call", "config": {"match_by": "name_occurrence"}},
        ], ["tool_calls", "workflow_steps"])

        if include_model:
            evaluate("public-document-qa-hybrid" if hybrid else "public-document-qa-bm25-control", "/execute", [{
                "case_key": "public-fastapi-dependency", "input": {
                    "user_input": "请调用 ask_knowledge 查询资料：FastAPI 的 Dependency Injection 系统有哪些特点？请引用资料文件名，不要凭记忆回答。",
                    "routing_mode": "llm_autonomy", "retrieval_mode": "hybrid_live" if hybrid else "bm25_only_control", "max_iterations": 3},
                "assertions": {"tools": {"required": ["ask_knowledge"], "allowed": ["ask_knowledge"]},
                    "trajectory": {"required_steps": ["ask_knowledge"]},
                    "tool_calls": [{"call_id": "expected-ask", "name": "ask_knowledge",
                        "arguments_schema": {"type": "object", "required": ["question"],
                                             "properties": {"question": {"type": "string", "minLength": 1}}},
                        "result_schema": {"type": "string", "minLength": 1}}]},
                "tags": ["real_public_data", "development", "hybrid_live" if hybrid else "bm25_only_control"]}], [
                    {"instance_id": "citation_presence_only", "id": "json_schema", "config": {
                        "actual_path": "/output/answer", "schema": {"type": "string", "pattern": "fastapi-features\\.md"}}},
                    {"instance_id": "sequence", "id": "trajectory"},
                    {"instance_id": "selection", "id": "tool_selection"},
                    {"instance_id": "call", "id": "tool_call", "config": {"match_by": "name_occurrence"}},
                ], ["tool_calls", "workflow_steps"])

        # Labels are written before execution. All three snapshots were inspected;
        # this development diagnostic has not received independent human review.
        component_cases = [{"case_key": "case-insensitive-dependency", "input": {"query": "dependency injection", "k": 1},
            "assertions": {"retrieval": {"judgment_status": "complete", "relevance": {
                "fastapi-features.md": 1, "fastapi-first-steps.md": 0, "fastapi-deployment.md": 0}}},
            "tags": ["real_public_data", "fastapi-0.115.0", "case_normalization"]}]
        baseline, agent, dataset, profile = evaluate("component-normalization", "/component/baseline", component_cases,
            [{"instance_id": "recall", "id": "rag", "config": {"metric": "recall", "k": 1}}], ["retrieval_results"])
        version = post(f"agents/{agent['id']}/versions", {"version": "casefold-1", "configuration": {
            "endpoint": endpoint + "/component/casefold"}, "effects": "read_only", "capabilities": ["retrieval_results"]})
        candidate = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": dataset["id"],
                                         "profile_version_id": profile["id"]})
        comparison = post("regressions/compare", {"baseline_batch_id": baseline["run"]["grading_batch_id"],
                                                "candidate_batch_id": candidate["grading_batch_id"]})
        candidate_report = client.get(f"/api/v1/evaluations/{candidate['id']}/report").json()
        candidate_results = client.get(f"/api/v1/evaluations/{candidate['id']}/results").json()
        candidate_traces = []
        for trial in candidate_report["trials"]:
            execution = client.get(f"/api/v1/executions/{trial['execution_id']}").json()
            trace = client.get(f"/api/v1/traces/{execution['trace_id']}").json()
            candidate_traces.append({"trial": trial, "execution": execution, "trace": trace})
            rows.append({"experiment": "component-casefold", "case_key": trial["case_key"], "trial_id": trial["trial_id"],
                "execution_id": trial["execution_id"], "verdict": trial["verdict"],
                "data_type": "real_public_data", "split": "development", "human_review": "pending"})
        records.append({"experiment": "component-casefold", "run": candidate, "report": candidate_report,
                        "results": candidate_results, "evidence": candidate_traces})
        if hybrid:
            evaluate("independent-hybrid-component", "/component/hybrid", component_cases,
                [{"instance_id": "recall", "id": "rag", "config": {"metric": "recall", "k": 1}}], ["retrieval_results"])
    code = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in Path("integrations/career").glob("*.py")}
    result = {"kind": "development_diagnostic", "created_at": datetime.now(timezone.utc).isoformat(),
        "platform_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "platform_worktree_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()),
        "bridge_files_sha256": code, "career_revision": REVISION, "include_real_model": include_model,
        "hybrid_requested": hybrid,
        "running_bridge": health.json(),
        "duration_seconds": round(time.monotonic() - started, 3), "experiments": records,
        "component_comparison": comparison, "limits": ["SQLite local coordinator; not PostgreSQL/Redis/Celery acceptance",
        "Constructed empty workflow state is not a real business sample",
        "Hybrid mode executed when requested; BM25 controls remain separately labelled",
        "Development labels; not frozen acceptance or independent human review", "One trial per case; no stability estimate",
        "Diagnostic recall threshold 1; not a business release threshold"],
        "acceptance": {"integration": "partial", "evaluation_validity": "insufficient_evidence",
                       "business_threshold": "insufficient_evidence"}}
    (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    with (output / "trials.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({"output": str(output), "experiments": [{"name": item["experiment"],
          "counts": item["report"]["counts"], "success_rate": item["report"]["success_rate"]} for item in records],
          "component_gate": comparison["report"]["gate"], "acceptance": result["acceptance"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:9011")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--include-model", action="store_true", help="Two routing modes; at most 3 outer model turns")
    parser.add_argument("--hybrid", action="store_true", help="Use the real vector/BM25/rerank index; also run an independent hybrid component")
    args = parser.parse_args()
    run(args.endpoint.rstrip("/"), args.output, args.include_model, args.hybrid)
