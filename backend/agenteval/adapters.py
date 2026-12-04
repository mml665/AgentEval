import asyncio
import ipaddress
import json
import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from agenteval.plugins import GRAPH_PLUGINS, PLUGINS

MAX_OUTPUT_BYTES = 1_048_576


class AgentFailure(Exception):
    def __init__(self, message, response=None, code="AGENT_PROTOCOL_OR_EXECUTION_ERROR"):
        super().__init__(message)
        self.response = response
        self.code = code


def validate_agent_config(adapter_type, configuration, settings):
    if "prompts" in configuration:
        prompts = configuration["prompts"]
        if adapter_type != "http" and not (adapter_type == "python" and configuration.get("plugin_id") == "agentops.support.v1"):
            raise ValueError("This plugin does not consume versioned node prompts")
        if not isinstance(prompts, dict) or not 1 <= len(prompts) <= 16:
            raise ValueError("Expected 1 to 16 named node prompts for an Agent")
        for node, prompt in prompts.items():
            if (not isinstance(node, str) or not node.strip() or len(node) > 100
                    or not isinstance(prompt, dict) or set(prompt) != {"version", "text"}
                    or any(not isinstance(prompt[k], str) or not prompt[k].strip() for k in prompt)
                    or len(prompt["version"]) > 64 or len(prompt["text"]) > 8000):
                raise ValueError("Each named prompt requires a version (1–64 characters) and text (1–8000)")
        if configuration.get("plugin_id") == "agentops.support.v1" and (
            set(prompts) != {"ResponseWriter"} or prompts["ResponseWriter"]["text"].count("{reply}") != 1
        ):
            raise ValueError("Offline support accepts one ResponseWriter template containing {reply} once")
        configuration = {key: value for key, value in configuration.items() if key != "prompts"}
    if adapter_type in ("python", "langgraph", "component"):
        registry = PLUGINS
        if adapter_type == "langgraph":
            # Do not import the framework in every API / ordinary Python process.
            registry = GRAPH_PLUGINS
        if adapter_type == "component":
            from agenteval.components import COMPONENTS
            registry = COMPONENTS
        if set(configuration) != {"plugin_id"} or configuration["plugin_id"] not in registry:
            raise ValueError("Only deployment-registered plugin_id values are supported")
    else:
        if "endpoint" not in configuration or set(configuration) - {"endpoint", "credential_version_id", "execution_control", "expected_model"}:
            raise ValueError("HTTP accepts endpoint and optional credential_version_id; inline secrets are forbidden")
        if "credential_version_id" in configuration and (not isinstance(configuration["credential_version_id"], str) or not configuration["credential_version_id"]):
            raise ValueError("credential_version_id must be a registered immutable reference")
        validate_url(configuration["endpoint"], settings)
        if configuration.get('execution_control') not in (None, 'agenteval.remote.v1'):
            raise ValueError('Unknown remote execution control protocol')
        if 'expected_model' in configuration and (not isinstance(configuration['expected_model'],str) or not 1<=len(configuration['expected_model'])<=128):
            raise ValueError('expected_model must be a nonempty model identity')


def validate_url(url, settings):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("An HTTP(S) endpoint without embedded credentials is required")
    if parsed.query or parsed.fragment:
        raise ValueError("Query strings and fragments are not allowed in registered endpoints")
    address = f"{parsed.hostname.lower()}:{parsed.port or (443 if parsed.scheme == 'https' else 80)}"
    if address not in settings.http_allowlist:
        raise ValueError("Endpoint is not in AGENTEVAL_HTTP_ALLOWLIST")
    if not getattr(settings, "allow_private_endpoints", False):
        reject_internal_address(parsed.hostname)


def reject_internal_address(hostname):
    """Reject allowlisted hostnames that resolve to internal or unsafe addresses.

    The allowlist match above already restricts which hosts may be called, but a
    public hostname can be re-pointed at an internal address (DNS rebinding) or a
    cloud metadata endpoint (169.254.169.254). Loopback stays allowed because local
    Agents are a supported deployment. A host that cannot be resolved at all is NOT
    blocked here: offline environments legitimately register non-resolvable test
    names, and the connection attempt will fail on its own. Set
    AGENTEVAL_ALLOW_PRIVATE_ENDPOINTS=1 to opt out for trusted intranet deployments.
    """
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        return
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split("%")[0])
        except ValueError:
            continue
        if ip.is_loopback:
            continue
        if ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"Endpoint resolves to a disallowed internal address: {ip}")


async def bounded_read(stream):
    data = bytearray()
    while chunk := await stream.read(65536):
        data.extend(chunk)
        if len(data) > MAX_OUTPUT_BYTES:
            raise AgentFailure("Agent output exceeded 1 MiB")
    return bytes(data)


def plugin_environment(settings):
    required = {"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "SYSTEMDRIVE",
        "COMSPEC", "PATHEXT", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    permitted = required | {"AGENTEVAL_RETRIEVER_ENDPOINT", "AGENTEVAL_RERANKER_ENDPOINT", "AGENTEVAL_HTTP_ALLOWLIST"} | {key for key in settings.plugin_env_allowlist if not key.upper().startswith("AGENTEVAL_")}
    normalize = str.upper if os.name == "nt" else lambda key: key
    permitted = {normalize(key) for key in permitted}
    return {**{key: value for key,value in os.environ.items() if normalize(key) in permitted},
        "PYTHONPATH": str(Path(__file__).resolve().parents[1]), "AGENTEVAL_STREAM_TRACE": "1"}


async def invoke(adapter_type, configuration, request, timeout, settings, trace_buffer=None, headers=None):
    validate_agent_config(adapter_type, configuration, settings)
    if "prompts" in configuration:
        request = {**request, "prompts": configuration["prompts"]}
    if adapter_type in ("python", "langgraph", "component"):
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "agenteval.plugin_host",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=262144,
            env=plugin_environment(settings),
        )
        async def collect():
            try:
                while line := await process.stderr.readline():
                    if trace_buffer is not None and len(trace_buffer) <= 1000:
                        try:
                            row = json.loads(line).get("agenteval_span")
                            if isinstance(row, dict) and "span_id" in row:
                                trace_buffer[row["span_id"]] = row
                        except (ValueError, AttributeError):
                            pass
            except (ValueError, OSError):
                pass
        collecting = asyncio.create_task(collect())
        try:
            async with asyncio.timeout(timeout):
                process.stdin.write(json.dumps({"adapter_type": adapter_type, "plugin_id": configuration["plugin_id"], "request": request}).encode())
                await process.stdin.drain()
                process.stdin.close()
                raw = await bounded_read(process.stdout)
                await process.wait()
                if process.returncode:
                    raise AgentFailure("Trusted Python plugin failed")
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
            try:
                await asyncio.wait_for(collecting, .5)
            except TimeoutError:
                collecting.cancel()
    else:
        if configuration.get("credential_version_id") and not headers:
            raise AgentFailure("Credential reference was not resolved", code="CREDENTIAL_UNAVAILABLE")
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as client:
                async with client.stream("POST", configuration["endpoint"], json=request, headers=headers or {}) as response:
                    if response.status_code != 200:
                        code = "HTTP_AUTH_REJECTED" if response.status_code == 401 else "HTTP_PERMISSION_DENIED" if response.status_code == 403 else "HTTP_REDIRECT_REJECTED" if 300 <= response.status_code < 400 else "HTTP_AGENT_STATUS_ERROR"
                        raise AgentFailure("HTTP Agent rejected the request", code=code)
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        data.extend(chunk)
                        if len(data) > MAX_OUTPUT_BYTES:
                            raise AgentFailure("Agent output exceeded 1 MiB")
                    raw = bytes(data)
        except (asyncio.CancelledError, httpx.TimeoutException):
            if configuration.get('execution_control') == 'agenteval.remote.v1':
                state = await cancel_remote(configuration, request, headers or {})
                if trace_buffer is not None and hasattr(trace_buffer, 'remote_control'):
                    trace_buffer.remote_control.update(state)
            raise
    try:
        response = json.loads(raw)
        if headers:
            from agenteval.credentials import contains_secret
            if contains_secret(response, headers):
                raise AgentFailure("Agent echoed a credential; result discarded", code="HTTP_SENSITIVE_RESPONSE_REJECTED")
        if not isinstance(response, dict) or "output" not in response:
            raise AgentFailure("Missing output", code="HTTP_PROTOCOL_ERROR" if adapter_type == "http" else "AGENT_PROTOCOL_OR_EXECUTION_ERROR")
        # Reject NaN/Infinity even if the remote serializer accepts them.
        json.dumps(response, allow_nan=False)
        if response.get("status") == "agent_failed":
            raise AgentFailure("Agent reported business failure", response, code="HTTP_BUSINESS_FAILURE" if adapter_type == "http" else "AGENT_PROTOCOL_OR_EXECUTION_ERROR")
        if response.get('status')=='outcome_unknown':
            raise AgentFailure('Remote execution outcome is unknown',response,code='HTTP_REMOTE_OUTCOME_UNKNOWN')
        if configuration.get('expected_model'):
            runtime=response.get('runtime')
            if not isinstance(runtime,dict) or runtime.get('model')!=configuration['expected_model']:
                raise AgentFailure('Remote model identity differs from the frozen Agent version',response,code='HTTP_MODEL_VERSION_MISMATCH')
        return response
    except (ValueError, TypeError, UnicodeError) as exc:
        raise AgentFailure("Agent returned an invalid JSON result", code="HTTP_INVALID_JSON" if adapter_type == "http" else "AGENT_PROTOCOL_OR_EXECUTION_ERROR") from None


async def cancel_remote(configuration, request, headers):
    """Opt-in same-origin control; acknowledgement never authorizes a retry."""
    from urllib.parse import urlunsplit
    from uuid import UUID
    key = str(UUID(request['execution_id']))
    parsed = urlsplit(configuration['endpoint'])
    url = urlunsplit((parsed.scheme, parsed.netloc, f'/executions/{key}/cancel', '', ''))
    state = {'state':'cleanup_unknown','cleanup_acknowledged':False,'safe_to_retry':False}
    try:
        async with httpx.AsyncClient(timeout=20,follow_redirects=False,trust_env=False) as client:
            async with client.stream('POST',url,headers=headers,json={}) as response:
                response.raise_for_status()
                raw=bytearray()
                async for part in response.aiter_bytes():
                    raw.extend(part)
                    if len(raw)>8192: return state
        value=json.loads(raw)
        if value.get('execution_id')==key and value.get('state') in ('completed','cancelled_confirmed','cleanup_unknown','not_found'):
            state['state']=value['state']
            state['cleanup_acknowledged']=value.get('cleanup_acknowledged') is True and value['state'] in ('completed','cancelled_confirmed')
    except (httpx.HTTPError,ValueError,TypeError):
        pass
    return state

