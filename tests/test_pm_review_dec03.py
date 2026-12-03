"""Synthetic fault experiments through the real scoring core, not real-Agent samples."""
import threading

import httpx
import pytest

from agenteval.environment import BrowserSaveEnvironment
from integrations.external.test_site import make_server


@pytest.mark.parametrize("mode,expected", [("saved", "passed"), ("not_saved", "failed"),
                                         ("unexpected", "failed"), ("transient_write", "failed"), ("unavailable", "unknown")])
def test_business_state_controls_verdict_instead_of_normal_answer(client, tmp_path, monkeypatch, mode, expected):
    server = make_server(tmp_path / "site.db", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    monkeypatch.setattr(BrowserSaveEnvironment, "base_url", f"http://127.0.0.1:{server.server_port}")
    async def invoke(adapter, configuration, request, *args, **kwargs):
        url = request["environment"]["site_url"]
        if mode == "saved":
            with httpx.Client(trust_env=False) as http:
                http.post(url + "save").raise_for_status()
        return {"output": {"answer": "Task completed and document saved successfully."}}
    monkeypatch.setattr("agenteval.adapters.invoke", invoke)
    if mode == "unavailable":
        def unavailable(self):
            raise ConnectionError("Independent state reader unavailable")
        monkeypatch.setattr(BrowserSaveEnvironment, "observe", unavailable)
    elif mode == "unexpected":
        monkeypatch.setattr(BrowserSaveEnvironment, "observe", lambda self: {"saved": ["fastapi-features.md", "unexpected.md"]})
    elif mode == "transient_write":
        monkeypatch.setattr(BrowserSaveEnvironment, "observe", lambda self: {"saved": ["fastapi-features.md"], "written_documents": ["fastapi-features.md", "unexpected.md"]})
    def post(path, body):
        return client.post("/api/v1/" + path, json=body).raise_for_status().json()
    try:
        project = post("projects", {"name": "PM business state regression"})
        agent = post("agents", {"project_id": project["id"], "name": "Synthetic bridge", "adapter_type": "http"})
        version = post(f"agents/{agent['id']}/versions", {"version": "1", "configuration": {"endpoint": "http://127.0.0.1:9001/execute"}})
        benchmark = post("benchmarks", {"project_id": project["id"], "name": "Controlled state"})
        bv = post(f"benchmarks/{benchmark['id']}/versions", {"version": "1", "cases": [{"case_key": "save", "input": {},
            "assertions": {"state": {"checks": [{"path": "/saved", "expected": ["fastapi-features.md"]}, {"path": "/written_documents", "expected": ["fastapi-features.md"]}]}}}]})
        profile = post("profile-versions", {"project_id": project["id"], "name": "Business state", "version": "1",
            "environment": {"adapter_id": "test.browser-save.v1"}, "evaluators": [
                {"instance_id": "protocol", "id": "json_schema", "required": False,
                 "config": {"schema": {"type": "object"}}}, {"instance_id": "business", "id": "state_assertion"}]})
        run = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": bv["id"], "profile_version_id": profile["id"]})
        report = client.get(f"/api/v1/evaluations/{run['id']}/report").json()
        assert report["trials"][0]["execution_status"] == "completed"
        assert report["trials"][0]["verdict"] == expected
        results = client.get(f"/api/v1/evaluations/{run['id']}/results").json()["items"]
        assert next(r["result"] for r in results if r["result"]["instance_id"] == "protocol")["passed"] is True
    finally:
        server.shutdown(); server.server_close(); thread.join()


def test_researcher_only_has_no_browser_site_dependency(tmp_path, monkeypatch):
    from integrations.external import pilot
    async def invoke(*args, **kwargs):
        return {"output": {"answer": "Synthetic research protocol result."}}
    monkeypatch.setattr("agenteval.adapters.invoke", invoke)
    def forbidden(*args, **kwargs):
        raise AssertionError("Researcher-only must not instantiate a browser-site client")
    monkeypatch.setattr(pilot.httpx, "Client", forbidden)
    pilot.run(tmp_path / "researcher-only", agents=("researcher",))
