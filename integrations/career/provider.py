"""DashScope adapter for the explicitly selected rerank model; no silent fallback."""
import math
import os
from urllib.parse import urlsplit

import httpx

DEFAULT_RERANK_URL = "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank"


def validate_endpoint(endpoint):
    value = urlsplit(endpoint)
    if (value.scheme != "https" or value.username or value.password or value.query or value.fragment
            or not value.hostname or not (value.hostname == "dashscope.aliyuncs.com"
                or value.hostname.endswith(".maas.aliyuncs.com"))):
        raise ValueError("Expected an official HTTPS DashScope/Model Studio endpoint")


def rerank(query, documents, top_n=10):
    model = os.getenv("DASHSCOPE_RERANK_MODEL", "qwen3-vl-rerank")
    if "rerank" not in model.lower():
        raise ValueError("A rerank model is required; embedding and chat models have different roles")
    endpoint = os.getenv("DASHSCOPE_RERANK_URL", DEFAULT_RERANK_URL)
    validate_endpoint(endpoint)
    if not documents or len(documents) > 100 or type(top_n) is not int or top_n < 1:
        raise ValueError("Rerank requires 1 to 100 documents and a positive top_n")
    key = os.getenv("DASHSCOPE_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("Rerank credential is not configured")
    payload = {"model": model, "input": {"query": query, "documents": documents},
               "parameters": {"top_n": min(top_n, len(documents)), "return_documents": False}}
    with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
        response = client.post(endpoint, json=payload, headers={"Authorization": "Bearer " + key})
        response.raise_for_status()
        value = response.json()
    results = value.get("output", {}).get("results")
    if not isinstance(results, list) or len(results) != min(top_n, len(documents)):
        raise ValueError("Rerank response omitted requested results")
    rows = []
    for row in results:
        index, score = row.get("index"), row.get("relevance_score")
        if (type(index) is not int or not 0 <= index < len(documents)
                or type(score) not in (int, float) or not math.isfinite(score)):
            raise ValueError("Invalid rerank index or score")
        rows.append((index, score))
    if len({index for index, _ in rows}) != len(rows):
        raise ValueError("Rerank returned duplicate document indices")
    return rows, {"model": model, "request_id": value.get("request_id"), "usage": value.get("usage")}
