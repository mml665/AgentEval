import asyncio
import json
import threading
from uuid import uuid4

import httpx
import pytest

from agenteval.evidence_coverage import channels
from integrations.career.evidence import Evidence
from integrations.external.instrumentation import model_wire
from integrations.external.lifecycle import ExecutionLedger, RemoteConflict


def test_missing_agent_channels_are_explicit_and_judge_is_not_agent_model():
    state = channels({}, [{"kind": "llm", "name": "llm.judge"}])
    assert set(state) == {"model", "tool", "retrieval", "browser"}
    assert all(c["status"] == "not_collected" for c in state.values())
    assert channels({"observations_complete": ["tool_calls"]}, [])["tool"]["status"] == "complete"
    assert channels({}, [{"kind": "browser", "name": "browser.repl_cell"}])["browser"]["status"] == "partial"


@pytest.mark.asyncio
@pytest.mark.parametrize('module', ['httpx','httpx2'])
async def test_real_httpx_boundary_records_stream_and_restores_client(monkeypatch, module):
    httpx = pytest.importorskip(module)
    monkeypatch.setenv("OPENAI_API_KEY", "private-fixture-secret")
    recorder = Evidence("00-" + "a"*32 + "-" + "b"*16 + "-01")
    original = httpx.AsyncClient.send
    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"answer":"hello"}\n\n'
            yield b'data: [DONE]\n\n'
    async def handler(request):
        return httpx.Response(200, stream=Stream())
    with model_wire(recorder):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            async with client.stream("POST", "https://fixture.invalid/chat/completions", json={"model": "fixture", "messages": ["private-fixture-secret"]}) as response:
                await response.aread()
    assert httpx.AsyncClient.send is original
    row = recorder.spans[0]
    assert row["status"] == "ok" and "hello" in row["attributes"]["output"]
    assert "private-fixture-secret" not in json.dumps(row)


@pytest.fixture
def ledger(tmp_path):
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever)
    thread.start()
    yield ExecutionLedger(tmp_path, loop)
    async def settle():
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    asyncio.run_coroutine_threadsafe(settle(), loop).result(3)
    loop.call_soon_threadsafe(loop.stop); thread.join(); loop.close()


def test_remote_delivery_is_deduplicated_after_restart(ledger):
    request = {"execution_id": str(uuid4()), "input": {"save": True}}
    writes = []
    async def task():
        writes.append(1)
        return {"output": {"saved": True}}
    first = ledger.invoke(request, task)
    restarted = ExecutionLedger(ledger.root.parent, ledger.loop)
    assert restarted.invoke({**request, "traceparent": "new-correlation"}, task) == first
    assert len(writes) == 1
    with pytest.raises(RemoteConflict):
        restarted.invoke({**request, "input": {}}, task)


def test_timeout_waits_for_finally_and_never_repeats_same_operation(ledger):
    request = {"execution_id": str(uuid4())}
    state = {"released": False, "writes": 0}
    async def task():
        try:
            await asyncio.sleep(5)
            state["writes"] += 1
        finally:
            await asyncio.sleep(.02)
            state["released"] = True
    result = ledger.invoke(request, task, timeout=.02, cleanup_timeout=1)
    assert state == {"released": True, "writes": 0}
    assert result["runtime"]["remote_execution"]["state"] == "cancelled_confirmed"
    assert not ledger.quarantined
    with pytest.raises(RemoteConflict):
        ledger.invoke(request, task)


def test_unacknowledged_cleanup_quarantines_across_restart(ledger):
    async def task():
        try:
            await asyncio.sleep(5)
        finally:
            await asyncio.sleep(.2)
    ledger.invoke({"execution_id": str(uuid4())}, task, timeout=.02, cleanup_timeout=.01)
    assert ledger.quarantined
    restarted = ExecutionLedger(ledger.root.parent, ledger.loop)
    with pytest.raises(RemoteConflict):
        restarted.invoke({"execution_id": str(uuid4())}, task)


@pytest.mark.asyncio
async def test_platform_timeout_requests_opt_in_remote_cancel(ledger):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from agenteval.adapters import invoke
    from agenteval.config import Settings
    request={'execution_id':str(uuid4()),'input':{}}
    released=threading.Event()
    async def slow():
        try:
            await asyncio.sleep(10)
            return {'output':'should not write'}
        finally:
            released.set()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_POST(self):
            length=int(self.headers.get('Content-Length',0)); self.rfile.read(length)
            if self.path.endswith('/cancel'):
                value=ledger.cancel(request['execution_id'],1)
            else:
                value=ledger.invoke(request,slow,timeout=5,cleanup_timeout=1)
            raw=json.dumps(value).encode()
            try:
                self.send_response(200); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            except OSError: pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever); thread.start()
    class Buffer(dict): pass
    buffer=Buffer(); buffer.remote_control={}
    try:
        config={'endpoint':f'http://127.0.0.1:{server.server_port}/execute','execution_control':'agenteval.remote.v1'}
        with pytest.raises(httpx.TimeoutException):
            await invoke('http',config,request,.1,Settings(http_allowlist=(f'127.0.0.1:{server.server_port}',)),buffer)
        assert released.is_set()
        assert buffer.remote_control=={'state':'cancelled_confirmed','cleanup_acknowledged':True,'safe_to_retry':False}
    finally:
        server.shutdown(); server.server_close(); thread.join()
