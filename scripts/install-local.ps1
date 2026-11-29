param([int]$Port = 8000)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $repoRoot
try {
    Get-Command python, npm -ErrorAction Stop | Out-Null
    if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
        & python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw '需要 Python 3.11+ 创建虚拟环境。' }
    }
    & .venv/Scripts/python.exe -m pip install -r requirements.lock
    if ($LASTEXITCODE -ne 0) { throw 'Python 依赖安装失败，请检查网络和 Python 版本。' }
    Push-Location -LiteralPath frontend
    try {
        & npm ci
        if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败，请检查 Node.js 和网络。' }
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw '前端构建失败。' }
    } finally { Pop-Location }
    if (-not (Test-Path -LiteralPath '.env.local')) {
        $bytes = New-Object byte[] 32
        $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        $key = [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
        $values = @('AGENTEVAL_AUTH_MODE=team', 'AGENTEVAL_SESSION_COOKIE_SECURE=0',
            "AGENTEVAL_SESSION_ORIGINS=http://127.0.0.1:$Port", 'AGENTEVAL_EXECUTION_MODE=local',
            'AGENTEVAL_DATABASE_URL=sqlite:///./data/local-team.db', "AGENTEVAL_CREDENTIAL_FINGERPRINT_KEY=$key")
        $stream = New-Object IO.FileStream((Join-Path $repoRoot '.env.local'), [IO.FileMode]::CreateNew)
        try {
            $encoding = New-Object Text.UTF8Encoding($false)
            $data = $encoding.GetBytes(($values -join "`n") + "`n")
            $stream.Write($data, 0, $data.Length)
        } finally { $stream.Dispose() }
    }
    Write-Host '本机体验依赖已安装，配置保存在 .env.local。执行 start-local.ps1 -TeamLocal，再按提示初始化管理员。'
} finally { Pop-Location }
