"""Deployment-owned state probes. Evidence is collected outside the Agent process."""
import sqlite3
import time
from pathlib import Path
from typing import Protocol

from pydantic import Field

from agenteval.contracts import Contract, canonical, digest, pointer


class StateCheck(Contract):
    path: str = Field(pattern=r"^/")
    expected: object


class StateAssertions(Contract):
    checks: list[StateCheck] = Field(min_length=1, max_length=100)


class EnvironmentAdapter(Protocol):
    def prepare(self, initial: dict) -> dict: ...
    def observe(self) -> dict: ...
    def reset(self) -> None: ...


class RefundEnvironment:
    """One private SQLite namespace per execution; never resets a shared business DB."""
    def __init__(self, root, execution_id):
        self.path = Path(root).resolve() / f"{execution_id}.sqlite3"

    def prepare(self, initial):
        if initial != {}:
            raise ValueError("sqlite.refund.v1 accepts an empty initial state only")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A redelivered execution must not erase a possibly committed external effect.
        if self.path.exists():
            raise FileExistsError("Environment namespace already exists")
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE refunds (order_id TEXT PRIMARY KEY, status TEXT NOT NULL)")
        return {"adapter_id": "sqlite.refund.v1", "database_path": str(self.path)}

    def observe(self):
        with sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True) as db:
            return {"refunds": [{"order_id": row[0], "status": row[1]} for row in
                                db.execute("SELECT order_id, status FROM refunds ORDER BY order_id")]}

    def reset(self):
        # Reset data but keep the namespace marker, preventing unsafe reuse after a crash.
        with sqlite3.connect(self.path) as db:
            db.execute("DELETE FROM refunds")
        if self.observe() != {"refunds": []}:
            raise RuntimeError("Environment reset verification failed")


ENVIRONMENTS = {"sqlite.refund.v1": RefundEnvironment}


class BrowserSaveEnvironment:
    """Independent observer for the controlled acceptance site, never Agent output."""
    base_url = "http://127.0.0.1:9014"

    def __init__(self, root, execution_id):
        import uuid
        self.session = uuid.UUID(execution_id).hex

    def prepare(self, initial):
        if initial != {}:
            raise ValueError("Controlled browser site uses an empty, unique namespace")
        return {"adapter_id": "test.browser-save.v1", "site_url": f"{self.base_url}/s/{self.session}/"}

    def observe(self):
        import httpx
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            value = client.get(f"{self.base_url}/s/{self.session}/state").raise_for_status().json()
        saved = value.get("saved")
        written = value.get("written_documents")
        if any(not isinstance(values, list) or any(not isinstance(v, str) for v in values) or len(set(values)) != len(values)
               for values in (saved, written)):
            raise ValueError("Invalid independent saved-state response")
        return {"saved": sorted(saved), "written_documents": sorted(written)}

    def reset(self):
        import httpx
        with httpx.Client(timeout=3, trust_env=False, follow_redirects=False) as client:
            client.delete(f"{self.base_url}/s/{self.session}/state").raise_for_status()
        if self.observe()["saved"] != []:
            raise RuntimeError("Controlled browser namespace reset failed")


ENVIRONMENTS["test.browser-save.v1"] = BrowserSaveEnvironment


def collect(adapter, allow_reset, persist=None):
    evidence = {"source": "independent_environment_adapter", "observed_at_ns": time.time_ns()}
    try:
        state = adapter.observe()
        evidence.update(status="observed", state=state, state_hash=digest(state))
    except Exception as exc:
        evidence.update(status="unavailable", error_code=type(exc).__name__)
    evidence["reset_status"] = "pending" if allow_reset else "deferred_unknown_effect"
    # Persist-before-reset is mandatory. A failed commit leaves the environment intact.
    from copy import deepcopy
    committed = persist(deepcopy(evidence)) if persist else False
    if allow_reset and committed and evidence["status"] == "observed":
        try:
            adapter.reset()
            evidence["reset_status"] = "verified"
        except Exception as exc:
            evidence.update(reset_status="failed", reset_error_code=type(exc).__name__)
        persist(deepcopy(evidence))
    elif allow_reset and not committed:
        evidence["reset_status"] = "deferred_uncommitted_snapshot"
    return evidence


def score_state(assertions, evidence):
    if not evidence or evidence.get("status") != "observed":
        return "missing_evidence", None, {"reason": "Independent environment snapshot unavailable"}
    if evidence.get("source") != "independent_environment_adapter" or evidence.get("state_hash") != digest(evidence.get("state")):
        return "evaluator_error", None, {"reason": "Environment snapshot source or integrity check failed"}
    checks = []
    for check in StateAssertions.model_validate(assertions).checks:
        try:
            actual = pointer(evidence["state"], check.path)
            passed = canonical(actual) == canonical(check.expected)
            checks.append({"path": check.path, "actual": actual, "expected": check.expected, "passed": passed})
        except (KeyError, IndexError, TypeError, ValueError):
            # A complete environment snapshot proves that the required field is absent.
            checks.append({"path": check.path, "expected": check.expected, "present": False, "passed": False})
    return "scored", float(all(c["passed"] for c in checks)), {
        "checks": checks, "state_hash": evidence["state_hash"], "source": evidence["source"]}
