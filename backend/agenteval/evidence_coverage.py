"""Coverage is explicit per channel; absence never proves no activity occurred."""


def channels(response, spans):
    response = response or {}
    observed = response.get("observations", {})
    complete = response.get("observations_complete", [])
    definitions = {"model": ("llm", None), "tool": ("tool", "tool_calls"),
                   "retrieval": ("component", "retrieval_results"), "browser": ("browser", "browser_actions")}
    result = {}
    for name, (kind, key) in definitions.items():
        # Judge calls are platform grading, not evidence of Agent model calls.
        rows = [s for s in spans if s.get("kind") == kind and s.get("name") != "llm.judge" and not s.get("name", "").startswith("judge")
                and s.get("attributes", {}).get("evidence.source") != "platform_judge"]
        count = max(len(rows), len(observed.get(key, [])) if key else 0)
        declared = key in complete if key else response.get("runtime", {}).get("model_channel_complete") is True
        interrupted = any(s.get("attributes", {}).get("span.open") or s.get("status") == "interrupted" for s in rows)
        status = "complete" if declared and not interrupted else "partial" if count else "not_collected"
        result[name] = {"status": status, "observed_count": count,
                        "meaning": "Declared instrumented scope only" if declared else "Missing records do not mean no calls occurred"}
    return result
