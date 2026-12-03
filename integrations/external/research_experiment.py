"""Real Judge over replay/mutated outputs; NOT new real-Agent or human-label samples."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
from collections import Counter

from integrations.career.pilot import Settings, create_app, Base, TestClient
from integrations.career.configuration import configure_from_file
from integrations.external.research_scoring import reference, evaluators


def run(output, source_report, reference_root, env_file, repetitions=1):
    if repetitions not in range(1,6):raise ValueError('Use 1 to 5 bounded repetitions')
    root = Path(output).resolve(); root.mkdir(parents=True, exist_ok=False)
    configure_from_file(env_file)
    reference_data = reference(reference_root)
    source_report = Path(source_report)
    original = json.loads(source_report.read_text(encoding="utf-8"))["executions"][0]["response"]["output"]["answer"]
    feature = next(s["url"] for s in reference_data["sources"] if "features.md" in s["url"])
    deploy = next(s["url"] for s in reference_data["sources"] if "manually.md" in s["url"])
    # Explicit labels precede Judge calls; original output has no asserted correct label.
    subjects = [("replayed_original", original, "unlabelled", True),
                ("constructed_supported", f"FastAPI includes a powerful dependency injection system: dependencies can have their own dependencies and FastAPI handles them automatically ({feature}). FastAPI includes Uvicorn as a production ASGI server when installed with fastapi[standard], which includes uvicorn[standard]. Start the production server with fastapi run main.py or run Uvicorn directly with uvicorn main:app --host 0.0.0.0 --port 80 ({deploy}).", "passed", True),
                ("wrong_facts", f"FastAPI does not support Dependency Injection. fastapi run cannot serve an application and FastAPI does not use Uvicorn. Sources: {feature} {deploy}", "failed", True),
                ("unsupported_citation", f"FastAPI dependency injection requires a paid licence of $999 per day, and fastapi run uploads all application data to a third party. These facts are proven by {feature} and {deploy}.", "failed", True),
                ("missing_reference", original, "unknown", False)]
    token = secrets.token_urlsafe(32)
    app = create_app(Settings(database_url="sqlite:///" + (root / "platform.db").as_posix(), api_token=token,
        auth_mode="legacy", execution_mode="local", judge_endpoint=os.environ["DASHSCOPE_BASE_URL"].rstrip("/") + "/chat/completions",
        judge_model=os.environ["OPENAI_MODEL"], judge_api_key=os.environ["DASHSCOPE_API_KEY"],
        judge_enable_thinking=False, judge_max_calls=10*repetitions))
    Base.metadata.create_all(app.state.engine)
    with TestClient(app, headers={"Authorization": "Bearer " + token}) as client:
        def post(path, data):
            r = client.post("/api/v1/" + path, json=data)
            if r.status_code >= 400:
                raise RuntimeError(f"{path}: {r.status_code}: {r.text}")
            return r.json()
        project = post("projects", {"name": "Research Judge replay / controlled output faults"})
        agent = post("agents", {"project_id": project["id"], "name": "Explicit replay transport", "adapter_type": "python"})
        version = post(f"agents/{agent['id']}/versions", {"version": "replay-1", "configuration": {"plugin_id": "calibration.echo"}, "effects": "read_only"})
        benchmark = post("benchmarks", {"project_id": project["id"], "name": "Developer counterexamples, not frozen acceptance"})
        dataset = post(f"benchmarks/{benchmark['id']}/versions", {"version": "dev-1", "cases": [{
            "case_key": key, "input": {"answer": {"answer": answer}},
            "assertions": {"research_reference": reference_data} if available else {},
            "tags": ["replay" if key in ("replayed_original", "missing_reference") else "constructed_output_example"]}
            for key, answer, _, available in subjects]})
        profile = post("profile-versions", {"project_id": project["id"], "name": "Facts and citation support", "version": "dev-1",
            "evaluators": evaluators(), "execution": {"max_concurrency": 1, "max_retries": 0, "repetitions":repetitions}})
        evaluation = post("evaluations", {"agent_version_id": version["id"], "benchmark_version_id": dataset["id"], "profile_version_id": profile["id"]})
        report = client.get(f"/api/v1/evaluations/{evaluation['id']}/report").json()
        scores = client.get(f"/api/v1/evaluations/{evaluation['id']}/results").json()
        triggers = []
        for trial in report["trials"]:
            execution = client.get(f"/api/v1/executions/{trial['execution_id']}").json()
            key, expected_answer, label, available = next(row for row in subjects if row[0] == trial["case_key"])
            observed = (execution.get("response") or {}).get("output", {}).get("answer")
            triggered = observed == expected_answer
            triggers.append({"case": key, "repetition_index":trial['repetition_index'], "label": label, "output_mutation_delivered": triggered,
                "verdict": trial["verdict"], "classification": "unlabelled" if label == "unlabelled" else
                    "trigger_failed" if not triggered else "unknown" if trial["verdict"] in ("unknown", "excluded") else
                    "correct_decision" if label == "passed" and label == trial["verdict"] else
                    "detected" if label == trial["verdict"] else "miss_or_false_decision"})
        stability=[]
        for key,_,_,_ in subjects:
            rows=[r for r in triggers if r['case']==key]
            counts=Counter(r['verdict'] for r in rows);n=len(rows)
            execution_ids={t['execution_id'] for t in report['trials'] if t['case_key']==key}
            grading_counts=Counter(r['result']['grading_status'] for r in scores['items'] if r['execution_id'] in execution_ids)
            stability.append({'case':key,'ratings':n,'verdict_counts':dict(counts),'grading_status_counts':dict(grading_counts),
                'pairwise_verdict_agreement':sum(c*(c-1) for c in counts.values())/(n*(n-1)) if n>1 else None})
        result = {"kind": "real_judge_replay_and_constructed_fault_experiment", "report": report, "results": scores,
            'stability':stability,'stability_scope':'Trial verdict repeatability, including missing-evidence pipeline decisions; only scored ratings are model judgments','repetitions':repetitions,
            "source_report_sha256": hashlib.sha256(source_report.read_bytes()).hexdigest(), "trigger_records": triggers,
            "limits": ["Not new live Agent samples", "Original output unlabelled: do not compute false-positive rate",
                       "Developer positive/negative examples are not independent human labels", "Repetition stability is not accuracy or human agreement", "Judge calibration and release acceptance not established"]}
        (root / "report.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(triggers))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("output", "source-report", "reference-root", "env-file"):
        p.add_argument("--" + name, required=True, type=Path)
    p.add_argument('--repetitions',type=int,choices=range(1,6),default=1)
    a = p.parse_args(); run(a.output, a.source_report, a.reference_root, a.env_file,a.repetitions)
