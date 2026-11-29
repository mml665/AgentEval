"""Exercise the published package with Docker and PowerShell, using isolated instances."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import tempfile
import time

import httpx


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", required=True, type=Path)
    args = parser.parse_args()
    package = args.package.resolve()
    image = (package / "image.txt").read_text().strip()
    stamp = secrets.token_hex(4)
    names = [f"ae-package-{stamp}", f"ae-package-{stamp}-restored"]
    ports = [free_port(), free_port()]
    report = {"checks": [], "image": image, "volumes_preserved": True}

    def sanitized(value):
        secret_values = [os.getenv("AGENTEVAL_BOOTSTRAP_PASSWORD", "")]
        for directory in directories:
            file = directory / ".env"
            if file.is_file():
                secret_values.extend(line.split("=", 1)[1] for line in file.read_text().splitlines()
                    if "=" in line and any(part in line.split("=", 1)[0] for part in ("KEY", "PASSWORD", "TOKEN", "SECRET")))
        secret_values.append(password)
        for secret in secret_values:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return value[-6000:]

    def command(parts, env=None):
        result = subprocess.run(parts, capture_output=True, text=True, encoding="utf-8", timeout=240, env=env)
        if result.returncode:
            operation = parts[parts.index("-Action") + 1] if "-Action" in parts else parts[0]
            raise RuntimeError("Package command failed: " + operation + "\n" + sanitized(result.stdout + result.stderr))
        return result.stdout

    with tempfile.TemporaryDirectory(prefix="ae-package-") as folder:
        root = Path(folder)
        directories = [root / "source", root / "restored"]
        backup = root / "backup"
        password = secrets.token_urlsafe(24)

        def manage(index, action, *extra):
            return command(["pwsh", "-NoProfile", "-File", str(package / "agenteval.ps1"), "-Action", action,
                "-Directory", str(directories[index]), "-Instance", names[index], "-Port", str(ports[index]), *extra])

        def compose(index, *parts, env=None):
            return command(["docker", "compose", "--project-name", names[index], "--env-file", str(directories[index] / ".env"),
                            "-f", str(package / "compose.yml"), *parts], env)

        @contextmanager
        def client(index):
            with httpx.Client(base_url=f"http://127.0.0.1:{ports[index]}/api/v1/",
                             headers={"Origin": f"http://127.0.0.1:{ports[0]}"}, timeout=20) as c:
                c.post("auth/login", json={"username": "admin", "password": password}).raise_for_status()
                c.headers["X-CSRF-Token"] = c.get("auth/session").raise_for_status().json()["csrf_token"]
                yield c

        try:
            manage(0, "install", "-Origin", f"http://127.0.0.1:{ports[0]}")
            config = (directories[0] / ".env").read_bytes()
            manage(0, "install", "-Origin", f"http://127.0.0.1:{ports[0]}")
            assert (directories[0] / ".env").read_bytes() == config
            report["checks"].append("clean_install_and_idempotency")
            manage(0, "start")
            compose(0, "exec", "-T", "-e", "AGENTEVAL_BOOTSTRAP_PASSWORD", "api", "python", "-m", "agenteval",
                    "init-admin", "--username", "admin", env={**os.environ, "AGENTEVAL_BOOTSTRAP_PASSWORD": password})
            with client(0) as c:
                deadline = time.monotonic() + 120
                sample = c.post("onboarding/sample").raise_for_status().json()
                while sample["status"] != "completed" and time.monotonic() < deadline:
                    time.sleep(1)
                    sample = c.post("onboarding/sample").raise_for_status().json()
                assert sample["status"] == "completed"
                comparison = c.get("regressions/" + sample["comparison_id"]).raise_for_status().json()
                decision = c.post("release-decisions", json={"comparison_id": comparison["id"]}).raise_for_status().json()
                assert decision["status"] == "blocked"
                frozen = decision["snapshot"]
                decision_id = decision["id"]
            manage(0, "check")
            report["checks"].append("personal_login_and_offline_evaluation")
            manage(0, "backup", "-Backup", str(backup))
            report["checks"].append("quiesced_full_backup")
            manage(1, "install", "-Origin", f"http://127.0.0.1:{ports[1]}")
            manage(1, "restore", "-Backup", str(backup))
            manage(1, "start")
            with client(1) as c:
                assert c.get("release-decisions/" + decision_id).raise_for_status().json()["snapshot"] == frozen
            report["checks"].append("independent_restore_preserves_fixed_report")
            manage(1, "stop")
            manage(1, "start")
            with client(1) as c:
                assert c.get("release-decisions/" + decision_id).raise_for_status().json()["snapshot"] == frozen
            report["checks"].append("service_restart_preserves_fixed_report")
            # Fixed image with an invalid runtime exercises failure and backup without changing the image.
            bad = "ghcr.io/mml665/agenteval@sha256:" + "0" * 64
            before = (directories[1] / ".env").read_bytes()
            try:
                manage(1, "upgrade", "-Image", bad, "-Backup", str(root / "before-failed-upgrade"))
            except RuntimeError:
                pass
            else:
                raise AssertionError("Unavailable upgrade image was accepted")
            assert (directories[1] / ".env").read_bytes() == before
            with client(1) as c:
                assert c.get("release-decisions/" + decision_id).raise_for_status().json()["snapshot"] == frozen
            report["checks"].append("failed_image_upgrade_preserves_current_service")
            report["status"] = "passed"
        except Exception as exc:
            report.update(status="failed", error_type=type(exc).__name__, error=sanitized(str(exc)))
            report["service_diagnostics"] = []
            for index in range(2):
                if (directories[index] / ".env").is_file():
                    try:
                        report["service_diagnostics"].append(sanitized(compose(index, "logs", "--no-color", "--tail", "60", "api", "db")))
                    except Exception:
                        pass
        finally:
            for index in range(2):
                if (directories[index] / ".env").is_file():
                    try:
                        manage(index, "stop")
                    except Exception:
                        report["cleanup_failed"] = True
        destination = Path(".build/package-acceptance.json")
        destination.parent.mkdir(exist_ok=True)
        destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
