"""Reproducible offline load test for the evaluation API.

The script starts a real API process on a throwaway SQLite database and drives the
built-in example plugin. That makes it an **offline platform-overhead test**: it
measures API latency, queueing, end-to-end run time and error rate without any
external model call. It is deliberately NOT a real-model performance test and its
numbers must never be reported as model latency.

Usage (from the repository root):
    .venv/Scripts/python.exe scripts/load_test.py --levels 1,5,10,20,50 --runs-per-level 10

The JSON report is written to .build/load-test/ and keeps every raw sample.
"""
import argparse
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.demo import EVALUATORS  # noqa: E402  (path set up above)

TERMINAL = {"completed", "agent_failed", "timed_out", "infrastructure_failed", "outcome_unknown", "cancelled"}
CAPABILITIES = ["tool_calls", "workflow_steps", "retrieval_results"]


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def percentile(values, p):
    """Nearest-rank percentile; returns None for an empty sample instead of 0."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, math.ceil(p / 100 * len(ordered)) - 1))]


def resource_sample(pid):
    """Best-effort CPU/RSS sample; returns None when psutil is unavailable."""
    try:
        import psutil
        process = psutil.Process(pid)
        with process.oneshot():
            return {"cpu_percent": process.cpu_percent(interval=None),
                    "rss_mb": round(process.memory_info().rss / 1_048_576, 1),
                    "threads": process.num_threads()}
    except Exception:
        return None


def wait_healthy(client, timeout):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if client.get("/health").status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def build_fixture(client):
    """Create one project/agent/benchmark/profile reused by every run."""
    def post(path, body):
        response = client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    project = post("/api/v1/projects", {"name": "Load"})
    agent = post("/api/v1/agents", {"project_id": project["id"], "name": "Orders", "adapter_type": "python"})
    version = post(f"/api/v1/agents/{agent['id']}/versions",
                   {"version": "1.0", "configuration": {"plugin_id": "example.order.v1"}, "capabilities": CAPABILITIES})
    benchmark = post("/api/v1/benchmarks", {"project_id": project["id"], "name": "Cases"})
    data = json.loads((ROOT / "benchmarks" / "orders.json").read_text(encoding="utf-8"))
    cases = post(f"/api/v1/benchmarks/{benchmark['id']}/versions", data)
    profile = post("/api/v1/profile-versions",
                   {"project_id": project["id"], "name": "Rules", "version": "1.0", "evaluators": EVALUATORS})
    return {"agent_version_id": version["id"], "benchmark_version_id": cases["id"], "profile_version_id": profile["id"]}


def run_level(client, body, concurrency, runs, timeout, api_pid):
    """Submit `runs` evaluations with `concurrency` in flight, then wait for terminal."""
    latencies, errors, started = [], [], {}

    def submit(_):
        t0 = time.perf_counter()
        try:
            response = client.post("/api/v1/evaluations", json=body)
            elapsed = time.perf_counter() - t0
            if response.status_code not in (200, 201, 202):
                errors.append({"stage": "submit", "status": response.status_code, "text": response.text[:300]})
                return None
            latencies.append(elapsed)
            return response.json()["id"]
        except Exception as exc:
            errors.append({"stage": "submit", "error": type(exc).__name__, "detail": str(exc)[:300]})
            return None

    sampled = resource_sample(api_pid)
    wall_start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        for run_id in pool.map(submit, range(runs)):
            if run_id:
                started[run_id] = time.perf_counter()

    end_to_end, pending = {}, set(started)
    deadline = time.time() + timeout
    while pending and time.time() < deadline:
        for run_id in list(pending):
            try:
                status = client.get(f"/api/v1/evaluations/{run_id}").json().get("status")
            except Exception:
                continue
            if status in TERMINAL:
                end_to_end[run_id] = time.perf_counter() - started[run_id]
                pending.discard(run_id)
        if pending:
            time.sleep(0.05)
    wall = time.perf_counter() - wall_start
    return {
        "concurrency": concurrency, "submitted": len(latencies), "errors": len(errors),
        "error_rate": len(errors) / runs if runs else None,
        "completed": len(end_to_end), "unfinished": len(pending),
        "api_latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95),
                           "p99": percentile(latencies, 99), "samples": len(latencies)},
        "end_to_end_ms": {"p50": percentile(list(end_to_end.values()), 50),
                          "p95": percentile(list(end_to_end.values()), 95),
                          "p99": percentile(list(end_to_end.values()), 99), "samples": len(end_to_end)},
        "throughput_runs_per_sec": len(end_to_end) / wall if wall else None,
        "wall_seconds": wall, "resource": sampled, "raw_errors": errors[:20],
    }


def main():
    parser = argparse.ArgumentParser(description="Offline load test for the evaluation API.")
    parser.add_argument("--levels", default="1,5,10,20,50", help="comma separated concurrency levels")
    parser.add_argument("--runs-per-level", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=180.0, help="per-level terminal wait")
    parser.add_argument("--output", default=None)
    args = parser.parse_args()

    levels = [int(x) for x in args.levels.split(",") if x.strip()]
    token = secrets.token_urlsafe(32)
    directory = Path(tempfile.mkdtemp(prefix="load-", dir=str(ROOT / ".build"))) if (ROOT / ".build").is_dir() \
        else Path(tempfile.mkdtemp(prefix="load-"))
    port = free_port()
    env = {**os.environ,
           "PYTHONPATH": str(ROOT / "backend") + os.pathsep + str(ROOT),
           "AGENTEVAL_API_TOKEN": token,
           "AGENTEVAL_DATABASE_URL": "sqlite:///" + (directory / "load.db").as_posix(),
           "AGENTEVAL_EXECUTION_MODE": "local"}
    subprocess.run([sys.executable, "-m", "agenteval", "init-db"], cwd=ROOT, env=env, check=True)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    log = (directory / "api.log").open("w", encoding="utf-8")
    process = subprocess.Popen([sys.executable, "-m", "agenteval", "serve", "--port", str(port)],
                               cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
    report = {"mode": "offline_simulated", "note": "Built-in example plugin; no external model. "
              "Do not report as real-model latency.", "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "runs_per_level": args.runs_per_level, "levels": []}
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                          headers={"Authorization": "Bearer " + token}, timeout=30) as client:
            if not wait_healthy(client, 30):
                raise RuntimeError("API did not become healthy")
            body = build_fixture(client)
            for level in levels:
                result = run_level(client, body, level, args.runs_per_level, args.timeout, process.pid)
                report["levels"].append(result)
                print(f"concurrency={level:>3}  submit_p95={_ms(result['api_latency_ms']['p95'])}  "
                      f"e2e_p95={_ms(result['end_to_end_ms']['p95'])}  "
                      f"errors={result['errors']}/{args.runs_per_level}  "
                      f"tput={result['throughput_runs_per_sec']:.2f}/s", flush=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()
    output = Path(args.output) if args.output else directory / "report.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"report: {output}")


def _ms(seconds):
    return f"{seconds * 1000:.0f}ms" if seconds is not None else "n/a"


if __name__ == "__main__":
    main()
