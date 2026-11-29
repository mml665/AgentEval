import json
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell is needed for the package wrapper")
def test_install_preserves_secrets_and_passes_complete_compose_arguments(tmp_path):
    # Intercept Docker before the script is invoked. No daemon or network is used.
    script = tmp_path / "invoke.ps1"
    manager = (Path(__file__).parents[1] / "deploy/agenteval.ps1").as_posix().replace("'", "''")
    destination = (tmp_path / "installation").as_posix().replace("'", "''")
    log = (tmp_path / "calls.jsonl").as_posix().replace("'", "''")
    script.write_text(f"""
function docker {{
    [IO.File]::AppendAllText('{log}', (ConvertTo-Json -Compress -InputObject @($args)) + [Environment]::NewLine)
    $global:LASTEXITCODE = 0
    if ($env:AGENTEVAL_JUDGE_API_KEY) {{ throw 'Inherited application environment reached Docker' }}
    if ($args[0] -eq 'info') {{ 'fixture-version' }}
}}
$env:AGENTEVAL_JUDGE_API_KEY='fixture-inherited-do-not-propagate'
& '{manager}' -Action install -Directory '{destination}' -Image ('ghcr.io/mml665/agenteval@sha256:' + ('a' * 64))
if ($env:AGENTEVAL_JUDGE_API_KEY -ne 'fixture-inherited-do-not-propagate') {{ throw 'Parent environment was changed' }}
""", encoding="utf-8")

    def install():
        return subprocess.run(["pwsh", "-NoProfile", "-File", str(script)], capture_output=True, text=True, encoding="utf-8", timeout=30)

    result = install()
    assert result.returncode == 0, result.stderr
    env = tmp_path / "installation/.env"
    saved = env.read_bytes()
    assert install().returncode == 0
    assert env.read_bytes() == saved
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ["compose", "version", "--short"] in calls
    assert any(parts[-2:] == ["config", "--quiet"] for parts in calls)
    assert any(parts[-1:] == ["pull"] for parts in calls)
    for line in saved.decode().splitlines():
        if "KEY=" in line or line.startswith("POSTGRES_PASSWORD="):
            assert line.split("=", 1)[1] not in result.stdout + result.stderr
