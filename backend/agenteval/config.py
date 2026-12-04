import os
import math
from urllib.parse import urlsplit
from dataclasses import dataclass, field


def optional_bool(name):
    value = os.getenv(name, "").strip().lower()
    if not value:
        return None
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true, false or empty")
    return value == "true"


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv(
        "AGENTEVAL_DATABASE_URL", "sqlite:///./data/agenteval.db"), repr=False)
    api_token: str = field(default_factory=lambda: os.getenv("AGENTEVAL_API_TOKEN", ""), repr=False)
    auth_mode: str = field(default_factory=lambda: os.getenv("AGENTEVAL_AUTH_MODE", "legacy"))
    legacy_token_enabled: bool = field(default_factory=lambda: os.getenv("AGENTEVAL_LEGACY_TOKEN_ENABLED", "0") == "1")
    session_cookie_secure: bool = field(default_factory=lambda: os.getenv("AGENTEVAL_SESSION_COOKIE_SECURE", "1") == "1")
    session_origins: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in os.getenv("AGENTEVAL_SESSION_ORIGINS", "https://localhost").split(",") if x.strip()))
    session_idle_seconds: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_SESSION_IDLE_SECONDS", "3600")))
    session_absolute_seconds: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_SESSION_ABSOLUTE_SECONDS", "43200")))
    credential_fingerprint_key: str = field(default_factory=lambda: os.getenv("AGENTEVAL_CREDENTIAL_FINGERPRINT_KEY", ""), repr=False)
    plugin_env_allowlist: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in os.getenv("AGENTEVAL_PLUGIN_ENV_ALLOWLIST", "").split(",") if x.strip()))
    trusted_proxy_ips: tuple[str, ...] = field(default_factory=lambda: tuple(x.strip() for x in os.getenv("AGENTEVAL_TRUSTED_PROXY_IPS", "").split(",") if x.strip()))
    admin_token: str = field(default_factory=lambda: os.getenv("AGENTEVAL_ADMIN_TOKEN", ""), repr=False)
    execution_mode: str = field(default_factory=lambda: os.getenv("AGENTEVAL_EXECUTION_MODE", "local"))
    broker_url: str = field(default_factory=lambda: os.getenv("AGENTEVAL_BROKER_URL", "redis://127.0.0.1:6379/0"), repr=False)
    lease_seconds: float = field(default_factory=lambda: float(os.getenv("AGENTEVAL_LEASE_SECONDS", "30")))
    project_concurrency: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_PROJECT_CONCURRENCY", "8")))
    judge_endpoint: str = field(default_factory=lambda: os.getenv("AGENTEVAL_JUDGE_ENDPOINT", ""))
    judge_model: str = field(default_factory=lambda: os.getenv("AGENTEVAL_JUDGE_MODEL", ""))
    judge_enable_thinking: bool | None = field(default_factory=lambda: optional_bool("AGENTEVAL_JUDGE_ENABLE_THINKING"))
    judge_api_key: str = field(default_factory=lambda: os.getenv("AGENTEVAL_JUDGE_API_KEY", ""), repr=False)
    judge_max_calls: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_JUDGE_MAX_CALLS", "100")))
    judge_input_micro_usd_per_million: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_JUDGE_INPUT_MICRO_USD_PER_MILLION", "-1")))
    judge_output_micro_usd_per_million: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_JUDGE_OUTPUT_MICRO_USD_PER_MILLION", "-1")))
    judge_max_micro_usd: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_JUDGE_MAX_MICRO_USD", "0")))
    judge_reserve_input_tokens: int = field(default_factory=lambda: int(os.getenv("AGENTEVAL_JUDGE_RESERVE_INPUT_TOKENS", "65536")))
    environment_root: str = field(default_factory=lambda: os.getenv("AGENTEVAL_ENVIRONMENT_ROOT", "./data/environments"))
    workspace_config_path: str = field(default_factory=lambda: os.getenv("AGENTEVAL_WORKSPACE_CONFIG_PATH", ""))

    def __post_init__(self):
        if self.judge_enable_thinking is not None and type(self.judge_enable_thinking) is not bool:
            raise ValueError("Judge thinking option must be boolean or unspecified")
        if self.auth_mode not in ("legacy", "team") or not 60 <= self.session_idle_seconds <= self.session_absolute_seconds <= 604800:
            raise ValueError("Invalid authentication mode or session lifetimes")
        import ipaddress
        for value in self.trusted_proxy_ips: ipaddress.ip_network(value, strict=False)
        for origin in self.session_origins:
            parsed = urlsplit(origin)
            if parsed.scheme not in ("https", "http") or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
                raise ValueError("Session origins must be exact HTTP(S) origins")
            if not self.session_cookie_secure and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
                raise ValueError("Insecure session cookies are limited to explicitly configured loopback origins")
            if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
                raise ValueError("Personal login requires HTTPS outside loopback development")
        if self.execution_mode not in ("local", "celery") or not math.isfinite(self.lease_seconds) or self.lease_seconds < 1 or self.project_concurrency < 1 or self.judge_max_calls < 1:
            raise ValueError("Invalid execution mode, lease or concurrency configuration")
        if self.judge_endpoint:
            endpoint = urlsplit(self.judge_endpoint)
            if endpoint.scheme not in ("http", "https") or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
                raise ValueError("Judge endpoint must be HTTP(S), without inline credentials, query or fragment")
        rates = (self.judge_input_micro_usd_per_million, self.judge_output_micro_usd_per_million)
        priced = all(0 <= rate <= 10**12 for rate in rates)
        if ((not priced and rates != (-1, -1)) or not 0 <= self.judge_max_micro_usd <= 10**12
                or not 1 <= self.judge_reserve_input_tokens <= 1_000_000
                or self.judge_max_micro_usd and (not priced or not any(rates))):
            raise ValueError("Invalid Judge prices, amount limit or input reservation")
    http_allowlist: tuple[str, ...] = field(default_factory=lambda: tuple(
        x.strip().lower() for x in os.getenv(
            "AGENTEVAL_HTTP_ALLOWLIST", "127.0.0.1:9001,localhost:9001").split(",") if x.strip()))
    # When false (default), an allowlisted hostname is additionally rejected if it
    # resolves to a private, link-local or reserved address. This blocks DNS
    # rebinding and cloud-metadata (169.254.169.254) abuse. Loopback stays allowed
    # so local Agents keep working. Set to 1 only for trusted intranet deployments.
    allow_private_endpoints: bool = field(
        default_factory=lambda: os.getenv("AGENTEVAL_ALLOW_PRIVATE_ENDPOINTS", "0") == "1")

