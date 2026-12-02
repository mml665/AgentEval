"""Exercise a real Career component defect lifecycle on a copied pilot database.

This is a developer diagnostic, not independent human review or business release.
No model calls: retest independently executes Career's BM25 component over snapshots.
"""
import argparse
import json
from pathlib import Path
import secrets
import sqlite3
from uuid import uuid4

from integrations.career.pilot import create_app, Settings, TestClient


def run(pilot, output):
    pilot, output = Path(pilot).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    history = json.loads((pilot / "report.json").read_text(encoding="utf-8"))
    baseline = next(x for x in history["experiments"] if x["experiment"] == "component-normalization")["run"]
    candidate = next(x for x in history["experiments"] if x["experiment"] == "component-casefold")["run"]
    with sqlite3.connect(pilot / "platform.db") as source, sqlite3.connect(output / "platform.db") as target:
        source.backup(target)
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(database_url="sqlite:///" + (output / "platform.db").as_posix(),
        api_token=token, http_allowlist=("127.0.0.1:9011",)))
    events = []
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        def post(path, data):
            result = client.post("/api/v1/" + path, json=data)
            result.raise_for_status()
            value = result.json()
            events.append({"operation": path, "result": value})
            (output / "progress.json").write_text(json.dumps(events, ensure_ascii=False, indent=2), encoding="utf-8")
            return value
        def get(path, **params):
            return client.get("/api/v1/" + path, params=params).raise_for_status().json()
        before = get(f"evaluations/{baseline['id']}/report")
        issue = post("quality/issues/import", {"grading_batch_id": baseline["grading_batch_id"]})["items"][0]
        for status in ("confirmed", "fix_in_progress", "ready_for_retest"):
            issue = post(f"quality/issues/{issue['id']}/update", {"expected_revision": issue["revision"],
                "status": status, "owner": "Acceptance developer diagnostic",
                "confirmed_cause": "Upstream BM25 preserves case; query dependency injection misses Dependency Injection. Candidate casefold normalizes both before tokenization.",
                "note": "Developer automation confirms deterministic component evidence; not independent blind review."})
        issue = post(f"quality/issues/{issue['id']}/scope", {"expected_revision": issue["revision"],
            "version_ids": [baseline["agent_version_id"], candidate["agent_version_id"]],
            "note": "Diagnostic scope explicitly includes the candidate until compatible retest."})
        def gate(candidate_batch):
            return get("quality/ci-gate", project_id=baseline["project_id"],
                baseline_batch_id=candidate["grading_batch_id"], candidate_batch_id=candidate_batch)
        blocked = gate(baseline["grading_batch_id"])
        retest = post(f"quality/issues/{issue['id']}/evaluations", {
            "agent_version_id": candidate["agent_version_id"], "request_key": str(uuid4())})
        settled = get(f"evaluations/{retest['id']}")
        batch = next(b for b in settled["grading_batches"] if b["revision"] == 0)
        issue = post(f"quality/issues/{issue['id']}/retest", {"expected_revision": issue["revision"],
            "grading_batch_id": batch["id"], "note": "Same fixed development case and profile; actual independent HTTP BM25 execution."})
        ready = gate(batch["id"])
        regression = post(f"quality/issues/{issue['id']}/regression-case", {})
        post(f"evaluations/{retest['id']}/regrade", {})
        insufficient = gate(batch["id"])
        after = get(f"evaluations/{baseline['id']}/report")
        result = {"kind": "developer_component_lifecycle_diagnostic", "source_pilot_revision": history["platform_revision"],
            "issue_status": issue["status"], "gates": {"before_retest": blocked, "after_retest": ready,
            "after_new_grading": insufficient}, "regression_case": regression, "events": events,
            "baseline_report_unchanged": before == after,
            "gate_reference": "Original passing casefold run; failing original then compatible passing retest are the candidates.",
            "issue_severity_note": "Imported warning is not a blocking Issue. The first gate is blocked by the actual failing candidate score.",
            "limits": ["Copied SQLite database; not PostgreSQL/Celery engineering acceptance",
                "Fixed development labels, not independently reviewed frozen acceptance labels",
                "Diagnostic gate thresholds only; not business release approval"]}
        (output / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        assert issue["status"] == "resolved" and before == after
        assert [blocked["status"], ready["status"], insufficient["status"]] == ["blocked", "ready", "insufficient"]
        print(json.dumps({"output": str(output), "issue": issue["status"], "gates": [blocked["status"], ready["status"], insufficient["status"]]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.pilot, args.output)
