from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from agenteval.db import Project, Run, SampleWorkspace
from test_product_workflow import guided_body
from test_team_security import ORIGIN, PASSWORD, team


def test_sample_is_durable_and_idempotent_in_its_own_project(client):
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: client.post("/api/v1/onboarding/sample").raise_for_status().json(), range(2)))
    assert len({value["project"]["id"] for value in responses}) == 1
    complete = client.post("/api/v1/onboarding/sample").raise_for_status().json()
    assert complete["status"] == "completed"
    again = client.post("/api/v1/onboarding/sample").raise_for_status().json()
    assert again["run_ids"] == complete["run_ids"]
    assert again["comparison_id"] == complete["comparison_id"]
    comparison = client.get("/api/v1/regressions/" + complete["comparison_id"]).json()
    assert comparison["report"]["baseline"]["success_rate"] == 1
    assert comparison["report"]["candidate"]["success_rate"] == .5
    assert comparison["report"]["gate"]["status"] == "failed"
    with client.app.state.sessions() as session:
        assert session.scalar(select(func.count()).select_from(SampleWorkspace)) == 1
        assert session.scalar(select(func.count()).select_from(Run)) == 2


def test_member_sample_has_independent_scope_and_machine_cannot_create_it(team):
    reader = team["reader"]["client"]
    value = reader.post("/api/v1/onboarding/sample").raise_for_status().json()
    project = value["project"]["id"]
    assert project not in (team["a"]["id"], team["b"]["id"])
    assert reader.get("/api/v1/auth/session").json()["project_roles"][project] == "evaluator"
    assert team["outsider"]["client"].get(f"/api/v1/workspace/{project}").status_code == 404


@pytest.mark.parametrize("method,evaluator", [("exact", "exact_match"), ("schema", "json_schema"),
    ("rules", "json_schema"), ("semantic", "llm_judge")])
def test_scoring_method_is_explicit_and_semantic_never_falls_back(client, method, evaluator):
    body = guided_body()
    body["answer_scoring"] = {"method": method}
    preview = client.post("/api/v1/onboarding/preview", json=body)
    if method == "semantic":
        assert preview.status_code == 422
        assert preview.json()["detail"]["code"] == "JUDGE_NOT_CONFIGURED"
        assert client.get("/api/v1/projects").json()["total"] == 0
    else:
        assert preview.status_code == 200, preview.text
        assert preview.json()["scoring"][0]["evaluator_id"] == evaluator


def test_initial_and_reset_credentials_require_personal_change_and_revoke_old_sessions(team):
    t = team
    created = t["post"]("team/users", {"username": "initial", "display_name": "Initial",
        "password": PASSWORD, "require_password_change": True})
    with TestClient(t["app"], base_url=ORIGIN, headers={"Origin": ORIGIN}) as member:
        assert member.post("/api/v1/auth/login", json={"username": "initial", "password": PASSWORD}).status_code == 200
        identity = member.get("/api/v1/auth/session").json()
        assert identity["must_change_password"]
        member.headers["X-CSRF-Token"] = identity["csrf_token"]
        assert member.get("/api/v1/projects").status_code == 403
        assert member.post("/api/v1/auth/password", json={"current_password": "wrong", "password": "new-private-password-only"}).status_code == 403
        assert member.post("/api/v1/auth/password", json={"current_password": PASSWORD, "password": "new-private-password-only"}).status_code == 200
        assert member.get("/api/v1/auth/session").status_code == 401
        assert member.post("/api/v1/auth/login", json={"username": "initial", "password": "new-private-password-only"}).status_code == 200
        assert not member.get("/api/v1/auth/session").json()["must_change_password"]
        t["post"](f"team/users/{created['id']}/password", {"password": "reset-temporary-password-only"})
        assert member.get("/api/v1/auth/session").status_code == 401
        assert member.post("/api/v1/auth/login", json={"username": "initial", "password": "reset-temporary-password-only"}).status_code == 200
        assert member.get("/api/v1/auth/session").json()["must_change_password"]


def test_configuration_diagnostics_hide_secret_values_and_require_admin(team, monkeypatch):
    monkeypatch.setenv("AGENTEVAL_AGENT_SECRET_DIAGNOSTIC", "do-not-return-this-test-value")
    assert team["reader"]["client"].get("/api/v1/operations/configuration").status_code == 403
    response = team["admin"].get("/api/v1/operations/configuration")
    assert response.status_code == 200
    assert "do-not-return-this-test-value" not in response.text
    checks = response.json()["checks"]
    assert next(row for row in checks if row["name"] == "语义 Judge")["state"] == "disabled"


def test_new_scoring_and_effects_survive_private_draft(team):
    c = team["developer"]["client"]
    body = {"expected_revision": 0, "payload": {"request_key": "ready-to-use-draft", "effects": "read_only",
        "answer_scoring": {"method": "schema", "output_schema": {"type": "object", "required": ["answer"]}}}}
    response = c.post(f"/api/v1/onboarding/drafts/{team['a']['id']}", json=body)
    assert response.status_code == 200, response.text
    payload = c.get(f"/api/v1/onboarding/drafts/{team['a']['id']}").json()["payload"]
    assert payload["effects"] == "read_only"
    assert payload["answer_scoring"]["output_schema"]["required"] == ["answer"]
