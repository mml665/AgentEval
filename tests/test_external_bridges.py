import json
import threading

import httpx
import pytest

from integrations.external.test_site import make_server
from integrations.external import service


def test_site_persists_idempotent_writes_and_separates_sessions(tmp_path):
    db = tmp_path / "site.db"
    server = make_server(db, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/s/"
        with httpx.Client(trust_env=False) as client:
            a, b = "a" * 32 + "/", "b" * 32 + "/"
            assert client.get(url + a + "state").json() == {"saved": [], "written_documents": []}
            assert "button" in client.get(url + a).text
            for _ in range(2):
                assert client.post(url + a + "save").status_code == 200
            assert client.get(url + a + "state").json() == {"saved": ["fastapi-features.md"], "written_documents": ["fastapi-features.md"]}
            assert client.get(url + b + "state").json() == {"saved": [], "written_documents": []}
            # A wrong write remains observable even if removed before final scoring.
            import sqlite3
            with sqlite3.connect(db) as connection:
                connection.execute("INSERT INTO saved VALUES (?,?)", ("a" * 32, "unexpected.md"))
                connection.execute("DELETE FROM saved WHERE document=?", ("unexpected.md",))
            state = client.get(url + a + "state").json()
            assert state["saved"] == ["fastapi-features.md"]
            assert state["written_documents"] == ["fastapi-features.md", "unexpected.md"]
            assert client.post(url + "../save").status_code == 404
    finally:
        server.shutdown(); server.server_close(); thread.join()
    import sqlite3
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT count(*) FROM saved").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_external_failure_preserves_collected_span_and_marks_channels_incomplete(tmp_path, monkeypatch):
    async def fail(kind, request, root, documents, recorder):
        with recorder.span("actual.started", "workflow"):
            raise ImportError("missing optional dependency")
    monkeypatch.setattr(service, "execute_recorded", fail)
    result = await service.execute("researcher", {"traceparent": "00-" + "a" * 32 + "-" + "b" * 16 + "-01"}, tmp_path, tmp_path)
    assert result["status"] == "agent_failed"
    assert result["observations_complete"] == []
    assert result["trace_spans"][0]["status"] == "error"
    assert result["runtime"]["terminal_evidence_complete"] is False
    assert result["runtime"]["adapter_sha256"] == service.ADAPTER_SHA256
    persisted = json.loads(next(tmp_path.glob("*-partial.json")).read_text(encoding="utf-8"))
    assert persisted == result
