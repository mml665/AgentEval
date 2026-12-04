import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agenteval.adapters import AgentFailure, invoke
from agenteval.config import Settings
from agenteval.plugins import order_agent


@pytest.fixture
def http_fixture():
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/")
                self.end_headers()
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            raw = json.dumps(order_agent(request)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server.server_port
    server.shutdown()
    server.server_close()
    thread.join()


async def test_http_agent_uses_actual_network_and_matches_python(http_fixture):
    port = http_fixture
    settings = Settings(http_allowlist=(f"127.0.0.1:{port}",))
    request = {"input": {"order_id": "1001"}}
    actual = await invoke("http", {"endpoint": f"http://127.0.0.1:{port}/invoke"}, request, 3, settings)
    assert actual == order_agent(request)
    python = await invoke("python", {"plugin_id": "example.order.v1"}, request, 3, settings)
    assert actual["output"] == python["output"]
    assert actual["observations"]["workflow_steps"] == python["observations"]["workflow_steps"]
    assert python["observations"]["tool_calls"][0]["call_id"] == "order.lookup"
    assert python["trace_spans"]


async def test_redirect_is_not_followed(http_fixture):
    port = http_fixture
    with pytest.raises(AgentFailure):
        await invoke("http", {"endpoint": f"http://127.0.0.1:{port}/redirect"}, {"input": {}}, 3,
                     Settings(http_allowlist=(f"127.0.0.1:{port}",)))


def test_empty_allowlist_rejects_every_endpoint():
    from agenteval.adapters import validate_url
    with pytest.raises(ValueError, match="AGENTEVAL_HTTP_ALLOWLIST"):
        validate_url("http://127.0.0.1:9001/invoke", Settings(http_allowlist=()))


def test_loopback_endpoint_is_allowed():
    from agenteval.adapters import validate_url
    validate_url("http://127.0.0.1:9001/invoke", Settings(http_allowlist=("127.0.0.1:9001",)))


@pytest.mark.parametrize("host", ["10.0.0.5", "192.168.1.10", "169.254.169.254", "172.16.5.4"])
def test_allowlisted_private_addresses_are_rejected(host):
    from agenteval.adapters import validate_url
    with pytest.raises(ValueError, match="disallowed internal address"):
        validate_url(f"http://{host}:9001/invoke", Settings(http_allowlist=(f"{host}:9001",)))


def test_private_address_allowed_only_with_explicit_opt_in():
    from agenteval.adapters import validate_url
    validate_url("http://10.0.0.5:9001/invoke",
                 Settings(http_allowlist=("10.0.0.5:9001",), allow_private_endpoints=True))


def test_allowlisted_hostname_resolving_to_metadata_is_rejected(monkeypatch):
    """A public name re-pointed at 169.254.169.254 (DNS rebinding) must be blocked."""
    from agenteval import adapters
    monkeypatch.setattr(adapters.socket, "getaddrinfo",
                        lambda *a, **k: [(2, 1, 6, "", ("169.254.169.254", 0))])
    with pytest.raises(ValueError, match="disallowed internal address"):
        adapters.validate_url("http://agent.example.com:443/invoke",
                              Settings(http_allowlist=("agent.example.com:443",)))


def test_non_resolvable_offline_names_are_not_blocked(monkeypatch):
    """Offline test environments register names no DNS can resolve; blocking them
    would break protocol fixtures. Resolution is left to the connection attempt."""
    from agenteval import adapters

    def unreachable(*_args, **_kwargs):
        raise adapters.socket.gaierror(8, "Name or service not known")

    monkeypatch.setattr(adapters.socket, "getaddrinfo", unreachable)
    adapters.validate_url("http://agent.test:443/invoke",
                          Settings(http_allowlist=("agent.test:443",)))

