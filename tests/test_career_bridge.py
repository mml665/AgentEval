"""Wire/security regressions do not require the third-party business environment."""
import httpx
import pytest

from agenteval.tracing import Recorder, validated
from integrations.career.evidence import CURRENT, Evidence, redact_secrets, safe_error
from integrations.career.service import LLM, Request, observed_classes


def test_real_platform_trace_flags_and_parentage_are_preserved():
    root = Recorder()
    with root.span("invoke", "execution"):
        recorder = Evidence(root.traceparent())
        with recorder.span("career.run", "workflow"):
            with recorder.span("get_job", "tool"):
                assert CURRENT.get() is recorder
        assert CURRENT.get() is None
    rows = validated(recorder.spans + root.records(), recorder.trace_id)
    assert len(rows) == 3
    assert {row["attributes"].get("evidence.source") for row in recorder.spans} == {"business_instrumentation"}


@pytest.mark.parametrize("traceparent", ["", "00-" + "0" * 32 + "-" + "1" * 16 + "-01",
    "00-" + "1" * 32 + "-" + "0" * 16 + "-01", "../state", "00-" + "1" * 32 + "-" + "2" * 16 + "-xx"])
def test_invalid_parent_cannot_create_an_orphan_or_request(traceparent):
    with pytest.raises(ValueError):
        Evidence(traceparent)
    with pytest.raises(ValueError):
        Request.model_validate({"run_id": "run", "trial_id": "trial", "execution_id": "exec", "session_id": "exec",
            "case_key": "case", "input": {"user_input": "test"}, "traceparent": traceparent})


def test_provider_errors_export_only_status_and_machine_code():
    response = httpx.Response(403, json={"code": "AllocationQuota.FreeTierOnly", "message": "private business payload"})
    cause = httpx.HTTPStatusError("secret", request=httpx.Request("POST", "https://example.test"), response=response)
    error = RuntimeError("another private message")
    error.__cause__ = cause
    assert safe_error(error) == {"type": "RuntimeError", "http_status": 403,
                                 "provider_code": "AllocationQuota.FreeTierOnly"}


def test_provider_secret_reflection_is_removed_before_evidence_export(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "pilot-secret-do-not-export")
    value = {"answer": "pilot-secret-do-not-export", "tools": [{"output": "token=pilot-secret-do-not-export"}]}
    assert redact_secrets(value) == {"answer": "[REDACTED]", "tools": [{"output": "token=[REDACTED]"}]}
    assert value["answer"] == "pilot-secret-do-not-export"


def test_same_turn_tool_ids_match_names_and_do_not_invent_model_calls():
    class Business:
        def _execute_tool(self, name, args):
            return name
        def _tool_error_message(self, output):
            return ""
    Agent, *_ = observed_classes((Business, object, object, object))
    recorder = Evidence("00-" + "1" * 32 + "-" + "2" * 16 + "-03")
    recorder.requests.append({"span_id": "model-span", "tool_calls": [{"id": "job-id", "name": "get_job"},
                                             {"id": "profile-id", "name": "get_profile"}]})
    with recorder.span("career.run", "workflow"):
        agent = Agent()
        agent._execute_tool("get_profile", {})
        agent._execute_tool("get_job", {})
        agent._execute_tool("get_job", {})
    assert [(c["call_id"], c["selection_origin"]) for c in recorder.calls[:2]] == [
        ("profile-id", "model"), ("job-id", "model")]
    assert recorder.calls[2]["selection_origin"] == "program"
    assert recorder.calls[2]["call_id"].startswith("program-")
    assert recorder.calls[0]["model_request_span_id"] == "model-span"
    assert all(c["end_ns"] >= c["start_ns"] and "output" in c for c in recorder.calls)


def test_exception_closes_span_and_restores_context_without_complete_claim():
    recorder = Evidence("00-" + "1" * 32 + "-" + "2" * 16 + "-01")
    with pytest.raises(TimeoutError):
        with recorder.span("model.call", "llm"):
            raise TimeoutError("private")
    assert recorder.spans[0]["status"] == "error"
    assert recorder.spans[0]["end_ns"] >= recorder.spans[0]["start_ns"]
    assert CURRENT.get() is None


def test_model_limit_prevents_a_ninth_provider_request():
    class Provider:
        def invoke(self, *args, **kwargs):
            pytest.fail("Budget rejection must happen before calling the provider")
    recorder = Evidence("00-" + "1" * 32 + "-" + "2" * 16 + "-01")
    recorder.requests = [{} for _ in range(8)]
    with recorder.span("career.run", "workflow"):
        with pytest.raises(RuntimeError, match="request limit"):
            LLM(Provider()).invoke("test")
