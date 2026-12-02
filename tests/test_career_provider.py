import httpx
import pytest

from integrations.career import provider
from integrations.career.configuration import apply_values


def test_explicit_file_replaces_inherited_credential_without_cross_provider_fallback(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "stale-dash-key")
    monkeypatch.setenv("OPENAI_API_KEY", "stale-openai-key")
    monkeypatch.setenv("OPENAI_MODEL", "stale-model")
    monkeypatch.delenv("AGENTEVAL_API_TOKEN", raising=False)
    apply_values({"OPENAI_API_KEY": "selected-key", "OPENAI_MODEL": "selected-model", "AGENTEVAL_API_TOKEN": "not-permitted"})
    import os
    assert os.getenv("DASHSCOPE_API_KEY") is None
    assert os.getenv("OPENAI_API_KEY") == "selected-key"
    assert os.getenv("OPENAI_MODEL") == "selected-model"
    assert os.getenv("AGENTEVAL_API_TOKEN") is None


def mock_provider(monkeypatch, output, check=None):
    real_client = httpx.Client
    def handle(request):
        if check:
            check(request)
        return httpx.Response(200, json={"request_id": "request-1", "output": {"results": output},
                                       "usage": {"total_tokens": 50}})
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key-only")
    monkeypatch.setenv("DASHSCOPE_RERANK_MODEL", "qwen3-vl-rerank")
    monkeypatch.delenv("DASHSCOPE_RERANK_URL", raising=False)
    monkeypatch.setattr(provider.httpx, "Client", lambda **kwargs: real_client(
        transport=httpx.MockTransport(handle), **kwargs))


def test_qwen_vl_uses_rerank_native_protocol_and_retains_usage(monkeypatch):
    import json
    def check(request):
        assert request.url.path == "/api/v1/services/rerank/text-rerank/text-rerank"
        body = json.loads(request.content)
        assert body["model"] == "qwen3-vl-rerank"
        assert body["input"] == {"query": "query", "documents": ["first", "second"]}
        assert body["parameters"]["top_n"] == 2
        assert request.headers["Authorization"] == "Bearer test-key-only"
    mock_provider(monkeypatch, [{"index": 1, "relevance_score": .9}, {"index": 0, "relevance_score": .1}], check)
    rows, meta = provider.rerank("query", ["first", "second"])
    assert rows == [(1, .9), (0, .1)]
    assert meta == {"model": "qwen3-vl-rerank", "request_id": "request-1", "usage": {"total_tokens": 50}}


@pytest.mark.parametrize("results", [[], [{"index": 0, "relevance_score": .8}] * 2,
    [{"index": 9, "relevance_score": .8}, {"index": 0, "relevance_score": .2}],
    [{"index": True, "relevance_score": .8}, {"index": 0, "relevance_score": .2}]])
def test_partial_duplicate_or_invalid_rankings_are_not_accepted(monkeypatch, results):
    mock_provider(monkeypatch, results)
    with pytest.raises(ValueError):
        provider.rerank("query", ["first", "second"])


def test_model_roles_and_credential_destination_are_checked_before_network(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_RERANK_MODEL", "qwen3.7-text-embedding")
    with pytest.raises(ValueError, match="different roles"):
        provider.rerank("query", ["text"])
    for url in ("http://dashscope.aliyuncs.com/rerank", "https://evil.example/rerank",
                "https://dashscope.aliyuncs.com/rerank?api_key=x", "https://a:secret@dashscope.aliyuncs.com/rerank"):
        with pytest.raises(ValueError):
            provider.validate_endpoint(url)
