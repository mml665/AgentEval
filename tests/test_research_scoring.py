"""Reference integrity and Judge wiring; fixtures do not establish model accuracy."""
import hashlib
import json

import pytest

from integrations.external.research_scoring import reference, evaluators
from agenteval.config import Settings
from test_judge import client, judge_server  # local HTTP contract fixtures, not model labels


@pytest.fixture
def snapshot(tmp_path):
    documents = tmp_path / "documents"
    documents.mkdir()
    sources = []
    for name, text in [("fastapi-features.md", "### Dependency Injection\nNested dependencies."),
                       ("fastapi-deployment.md", "When you install FastAPI it includes Uvicorn. fastapi run main.py"),
                       ("fastapi-first-steps.md", "fastapi dev main.py")]:
        raw = text.encode()
        (documents / name).write_bytes(raw)
        sources.append({"file": name, "url": "https://example.org/" + name,
                        "sha256": hashlib.sha256(raw).hexdigest()})
    (tmp_path / "sources.json").write_text(json.dumps({"sources": sources}))
    return tmp_path


def test_reference_changes_or_duplicate_documents_fail_closed(snapshot):
    assert len(reference(snapshot)["sources"]) == 3
    path = snapshot / "documents/fastapi-features.md"
    path.write_text("Changed source, even if the Agent says it is correct")
    with pytest.raises(ValueError, match="snapshot changed"):
        reference(snapshot)
    manifest = snapshot / "sources.json"
    data = json.loads(manifest.read_text())
    data["sources"][0] = data["sources"][1]
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="distinct"):
        reference(snapshot)


def test_reference_cannot_read_outside_snapshot(snapshot):
    manifest = snapshot / "sources.json"
    data = json.loads(manifest.read_text())
    data["sources"][0]["file"] = "../outside.md"
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        reference(snapshot)


@pytest.mark.parametrize("value,expected", [("", None), ("false", False), ("true", True)])
def test_thinking_environment_is_explicit(monkeypatch, value, expected):
    monkeypatch.setenv("AGENTEVAL_JUDGE_ENABLE_THINKING", value)
    assert Settings().judge_enable_thinking is expected
    monkeypatch.setenv("AGENTEVAL_JUDGE_ENABLE_THINKING", "typo")
    with pytest.raises(ValueError):
        Settings()


def test_research_pilot_keeps_reference_out_of_agent_input(tmp_path, monkeypatch, snapshot):
    from integrations.external import pilot
    requests = []
    async def invoke(adapter, configuration, request, *args, **kwargs):
        requests.append(request)
        return {"output": {"answer": "Synthetic protocol answer; not a business label."}}
    monkeypatch.setattr("agenteval.adapters.invoke", invoke)
    pilot.run(tmp_path / "pilot", agents=("researcher",), reference_root=snapshot)
    assert requests and "research_reference" not in json.dumps(requests)
    report = json.loads((tmp_path / "pilot/researcher.json").read_text(encoding="utf-8"))
    assert report["assessment"]["business"] == "unknown"
    assert report["assessment"]["release"] == "insufficient"


def test_two_required_research_judges_use_hidden_reference_and_missing_is_unknown(client, judge_server, snapshot):
    def post(path, body):
        response = client.post("/api/v1/" + path, json=body)
        assert response.status_code in (201, 202), response.text
        return response.json()
    project = post("projects", {"name": "Research contract"})
    agent = post("agents", {"project_id": project["id"], "name": "Replay fixture", "adapter_type": "python"})
    version = post(f"agents/{agent['id']}/versions", {"version": "1", "configuration": {"plugin_id": "calibration.echo"}})
    benchmark = post("benchmarks", {"project_id": project["id"], "name": "Reference presence"})
    data = reference(snapshot)
    dataset = post(f"benchmarks/{benchmark['id']}/versions", {"version": "1", "cases": [
        {"case_key": key, "input": {"answer": {"answer": "Fixture research answer"}}, "assertions": assertions}
        for key, assertions in [("available", {"research_reference": data}), ("missing", {})]]})
    profile = post("profile-versions", {"project_id": project["id"], "name": "Required research scores", "version": "1", "evaluators": evaluators()})
    run = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": dataset["id"], "profile_version_id": profile["id"]})
    trials = client.get(f"/api/v1/evaluations/{run['id']}/report").json()["trials"]
    assert {t["case_key"]: t["verdict"] for t in trials} == {"available": "passed", "missing": "unknown"}
    assert len(judge_server["requests"]) == 2
    for request in judge_server["requests"]:
        subject = json.loads(request["messages"][1]["content"])
        assert subject["reference"] == data
        assert "research_reference" not in json.dumps(subject["input"])
