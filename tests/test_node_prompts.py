import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from agenteval.adapters import validate_agent_config
from agenteval.config import Settings
from agenteval.tracing import Recorder, model_call


def test_fixed_writer_prompt_changes_only_the_candidate():
    dataset = json.loads(Path("benchmarks/agentops_support.json").read_text(encoding="utf-8"))
    case = dataset["cases"][0]
    prompts = {"ResponseWriter": {"version": "candidate", "text": "A: {reply}"}}
    for config, prefix in [({}, ""), ({"prompts": prompts}, "A: "), ({}, "")]:
        plugin = "agentops.support.v1"
        validate_agent_config("python", {"plugin_id": plugin, **config}, Settings())
        packet = {"plugin_id": plugin, "request": {"input": case["input"], **config}}
        result = subprocess.run([sys.executable, "-m", "agenteval.plugin_host"],
                                env={**os.environ, "PYTHONPATH": str(Path("backend").resolve())},
                                input=json.dumps(packet).encode(), capture_output=True, check=True, timeout=20)
        response = json.loads(result.stdout)
        assert response["output"] == prefix + case["assertions"]["expected_output"]
        writer = next(s for s in response["trace_spans"] if s["name"] == "ResponseWriter")
        assert writer["attributes"].get("prompt.version") == ("candidate" if config else None)


def test_offline_writer_rejects_unused_templates():
    with pytest.raises(ValueError):
        validate_agent_config("python", {"plugin_id": "agentops.support.v1",
                              "prompts": {"ResponseWriter": {"version": "v1", "text": "bad"}}}, Settings())


def test_model_call_records_partial_usage_and_errors():
    recorder = Recorder()
    with recorder.span("agent", "agent"):
        with model_call("example", prompt_version="v2") as usage:
            usage["output_tokens"] = 0
        with pytest.raises(TimeoutError), model_call("example"):
            raise TimeoutError()
    good, failed = [span for span in recorder.records() if span["kind"] == "llm"]
    assert good["attributes"]["gen_ai.usage.output_tokens"] == 0
    assert "gen_ai.usage.input_tokens" not in good["attributes"]
    assert good["attributes"]["prompt.version"] == "v2"
    assert failed["status"] == "error"
