import json
from pathlib import Path


def test_agentops_support_benchmark(client, setup_run):
    assert "agentops.support.v1" in client.get("/api/v1/onboarding/options").json()["python"]
    post = setup_run["post"]
    version = post(f"agents/{setup_run['agent']['id']}/versions", {
        "version": "support", "configuration": {"plugin_id": "agentops.support.v1"},
        "effects": "read_only", "capabilities": ["tool_calls", "workflow_steps"],
    })
    dataset = json.loads(Path("benchmarks/agentops_support.json").read_text(encoding="utf-8"))
    benchmark = post("benchmarks", {"project_id": setup_run["project"]["id"], "name": "AgentOps"})
    cases = post(f"benchmarks/{benchmark['id']}/versions", dataset)
    profile = post("profile-versions", {
        "project_id": setup_run["project"]["id"], "name": "Support rules", "version": "1",
        "evaluators": [{"id": rule, "instance_id": rule}
                       for rule in ("exact_match", "tool_selection", "trajectory")],
    })
    run = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": cases["id"],
                               "profile_version_id": profile["id"]})
    report = client.get(f"/api/v1/evaluations/{run['id']}/report").json()
    assert report["run_status"] == "completed"
    assert report["success_rate"] == report["scoring_coverage"] == 1
