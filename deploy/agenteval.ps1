param(
    [Parameter(Mandatory)][ValidateSet('install','check','start','stop','init-admin','backup','restore','upgrade')][string]$Action,
    [string]$Directory = $PSScriptRoot,
    [string]$Origin = 'http://127.0.0.1:8000',
    [string]$Image,
    [string]$Username = 'admin',
    [string]$Backup,
    [ValidatePattern('^[a-z][a-z0-9-]{2,45}$')][string]$Instance = 'agenteval',
    [int]$Port = 8000
)
$ErrorActionPreference = 'Stop'
$releaseRoot = [IO.Path]::GetFullPath($Directory)
$compose = Join-Path $PSScriptRoot 'compose.yml'
$envFile = Join-Path $releaseRoot '.env'
$utf8 = New-Object System.Text.UTF8Encoding($false)
function Invoke-Docker([string[]]$Arguments) {
    $overrides = @{}
    foreach ($item in Get-ChildItem Env:) {
        if ($item.Name -match '^(AGENTEVAL_|COMPOSE_)' -or $item.Name -eq 'POSTGRES_PASSWORD') {
            $overrides[$item.Name] = $item.Value
            [Environment]::SetEnvironmentVariable($item.Name, $null, 'Process')
        }
    }
    try {
        & docker @Arguments
        if ($LASTEXITCODE -ne 0) { throw 'Docker 操作失败，请检查 Docker 服务、镜像访问权限及上方错误。' }
    } finally {
        foreach ($key in $overrides.Keys) { [Environment]::SetEnvironmentVariable($key, $overrides[$key], 'Process') }
    }
}
function Invoke-Compose([string[]]$Arguments) {
    Invoke-Docker (@('compose', '--project-name', $Instance, '--env-file', $envFile, '-f', $compose) + $Arguments)
}
function Read-Settings {
    $values = @{}
    foreach ($line in [IO.File]::ReadAllLines($envFile)) {
        if ($line -match '^([A-Z][A-Z0-9_]*)=(.*)$') { $values[$Matches[1]] = $Matches[2] }
    }
    return $values
}
function New-Secret {
    $bytes = New-Object byte[] 32
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
}
function Set-Image([string]$Value) {
    if ($Value -notmatch '^ghcr\.io/mml665/agenteval@sha256:[a-f0-9]{64}$') { throw '镜像须为发布包提供的 ghcr.io/mml665/agenteval@sha256:摘要。' }
    $lines = [IO.File]::ReadAllLines($envFile) | Where-Object { $_ -notmatch '^AGENTEVAL_IMAGE=' }
    [IO.File]::WriteAllLines($envFile, @($lines; "AGENTEVAL_IMAGE=$Value"), $utf8)
}
Get-Command docker -ErrorAction Stop | Out-Null
Invoke-Docker -Arguments @('info', '--format', '{{.ServerVersion}}')
Invoke-Docker -Arguments @('compose', 'version', '--short')
if ($Action -eq 'install') {
    if ($Port -lt 1024 -or $Port -gt 65535) { throw '端口需介于 1024 与 65535。' }
    $address = [Uri]$Origin
    if (-not $address.IsAbsoluteUri -or $address.Scheme -notin @('http','https') -or $address.UserInfo -or $address.Query -or $address.Fragment -or $address.AbsolutePath -ne '/') { throw 'Origin 需是精确的 HTTP(S) 页面来源。' }
    if ($address.Scheme -eq 'http' -and $address.Host -notin @('127.0.0.1','localhost','[::1]')) { throw '团队页面使用 HTTPS，HTTP 仅支持本机回环地址。' }
    [IO.Directory]::CreateDirectory($releaseRoot) | Out-Null
    if (-not (Test-Path -LiteralPath $envFile)) {
        if (-not $Image) {
            $imageFile = Join-Path $PSScriptRoot 'image.txt'
            if (Test-Path -LiteralPath $imageFile) { $Image = [IO.File]::ReadAllText($imageFile).Trim() }
        }
        if ($Image -notmatch '^ghcr\.io/mml665/agenteval@sha256:[a-f0-9]{64}$') { throw '缺少固定镜像，请使用 CI 发布包或传入 -Image。' }
        $secure = if ($address.Scheme -eq 'https') { '1' } else { '0' }
        $values = @("AGENTEVAL_IMAGE=$Image", "AGENTEVAL_API_PORT=$Port", "AGENTEVAL_SESSION_ORIGINS=$($Origin.TrimEnd('/'))",
            "AGENTEVAL_SESSION_COOKIE_SECURE=$secure", "POSTGRES_PASSWORD=$(New-Secret)",
            "AGENTEVAL_CREDENTIAL_FINGERPRINT_KEY=$(New-Secret)", "AGENTEVAL_ARCHIVE_SIGNING_KEY=$(New-Secret)")
        # CreateNew keeps concurrent/repeated installs from overwriting existing identities.
        $stream = New-Object IO.FileStream($envFile, [IO.FileMode]::CreateNew)
        try { $bytes = $utf8.GetBytes(($values -join "`n") + "`n"); $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
    }
    Invoke-Compose -Arguments @('config', '--quiet')
    Invoke-Compose -Arguments @('pull')
    Write-Host '配置和镜像准备完成。执行 start，再执行 init-admin 初始化首位管理员。'
    return
}
if (-not (Test-Path -LiteralPath $envFile)) { throw '缺少 .env，请先执行 install。' }
$settings = Read-Settings
if ($settings.AGENTEVAL_IMAGE -notmatch '^ghcr\.io/mml665/agenteval@sha256:[a-f0-9]{64}$') { throw '配置中镜像未固定到发布摘要。' }
Invoke-Compose -Arguments @('config', '--quiet')
switch ($Action) {
    'check' {
        Invoke-Compose -Arguments @('ps')
        Invoke-Compose -Arguments @('exec', '-T', 'api', 'python', '-m', 'agenteval', 'check')
    }
    'start' {
        $containerIds = Invoke-Compose -Arguments @('ps', '-q', 'api')
        if (-not $containerIds) {
            $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, [int]$settings.AGENTEVAL_API_PORT)
            try { $listener.Start() } catch { throw 'API 端口已占用，请检查该端口或修改 AGENTEVAL_API_PORT。' } finally { $listener.Stop() }
        }
        Invoke-Compose -Arguments @('up', '-d', '--wait', '--wait-timeout', '180')
        Write-Host '服务已启动。首次使用执行 init-admin，登录后打开系统设置与自检。'
    }
    'stop' { Invoke-Compose -Arguments @('stop') }
    'init-admin' {
        Invoke-Compose -Arguments @('exec', 'api', 'python', '-m', 'agenteval', 'init-admin', '--username', $Username)
    }
    'backup' {
        $backupRoot = if ($Backup) { [IO.Path]::GetFullPath($Backup) } else { Join-Path $releaseRoot ("backup-" + (Get-Date -Format 'yyyyMMdd-HHmmss')) }
        if (Test-Path -LiteralPath $backupRoot) { throw '备份目标已存在，请指定新的空目录。' }
        [IO.Directory]::CreateDirectory($backupRoot) | Out-Null
        $helper = "$Instance-backup-" + [Guid]::NewGuid().ToString('N').Substring(0,8)
        Invoke-Compose -Arguments @('stop', 'api', 'worker', 'dispatcher')
        try {
            $dbId = (Invoke-Compose -Arguments @('ps', '-q', 'db')).Trim()
            Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_dump', '-U', 'agenteval', '-d', 'agenteval', '-Fc', '-f', '/tmp/agenteval-backup.dump')
            Invoke-Docker -Arguments @('cp', "${dbId}:/tmp/agenteval-backup.dump", (Join-Path $backupRoot 'database.dump'))
            Invoke-Compose -Arguments @('run', '--name', $helper, '--no-deps', 'api', 'tar', '-czf', '/tmp/environments.tar.gz', '-C', '/app/data/environments', '.')
            Invoke-Docker -Arguments @('cp', "${helper}:/tmp/environments.tar.gz", (Join-Path $backupRoot 'environments.tar.gz'))
            Copy-Item -LiteralPath $envFile -Destination (Join-Path $backupRoot 'deployment.env')
            $hashes = @{}
            foreach ($name in @('database.dump','environments.tar.gz','deployment.env')) { $hashes[$name] = (Get-FileHash -LiteralPath (Join-Path $backupRoot $name) -Algorithm SHA256).Hash }
            [IO.File]::WriteAllText((Join-Path $backupRoot 'manifest.json'), (@{ image=$settings.AGENTEVAL_IMAGE; hashes=$hashes } | ConvertTo-Json -Depth 3), $utf8)
            Write-Host "备份已写入 $backupRoot。该目录含身份数据和部署密钥，请按管理员手册保护。"
        } finally {
            & docker rm $helper 2>$null | Out-Null
            Invoke-Compose -Arguments @('up', '-d', '--wait', '--wait-timeout', '180')
        }
    }
    'restore' {
        if (-not $Backup) { throw '恢复需要 -Backup 指定备份目录，并使用新的 -Instance 和目录。' }
        $volumes = Invoke-Docker -Arguments @('volume', 'ls', '--filter', "label=com.docker.compose.project=$Instance", '--format', '{{.Name}}')
        if ($volumes) { throw '恢复仅支持没有既有数据卷的独立实例，请使用新的 -Instance。' }
        $source = [IO.Path]::GetFullPath($Backup)
        $manifest = Get-Content -LiteralPath (Join-Path $source 'manifest.json') -Raw | ConvertFrom-Json
        foreach ($name in @('database.dump','environments.tar.gz','deployment.env')) {
            if ((Get-FileHash -LiteralPath (Join-Path $source $name) -Algorithm SHA256).Hash -ne $manifest.hashes.$name) { throw '备份摘要不匹配。' }
        }
        Copy-Item -LiteralPath (Join-Path $source 'deployment.env') -Destination $envFile
        $lines = [IO.File]::ReadAllLines($envFile) | Where-Object { $_ -notmatch '^AGENTEVAL_API_PORT=' }
        [IO.File]::WriteAllLines($envFile, @($lines; "AGENTEVAL_API_PORT=$Port"), $utf8)
        Invoke-Compose -Arguments @('up', '-d', '--wait', 'db', 'redis')
        $dbId = (Invoke-Compose -Arguments @('ps', '-q', 'db')).Trim()
        Invoke-Docker -Arguments @('cp', (Join-Path $source 'database.dump'), "${dbId}:/tmp/agenteval-restore.dump")
        Invoke-Compose -Arguments @('exec', '-T', 'db', 'pg_restore', '-U', 'agenteval', '-d', 'agenteval', '--exit-on-error', '/tmp/agenteval-restore.dump')
        $helper = "$Instance-restore-" + [Guid]::NewGuid().ToString('N').Substring(0,8)
        try {
            Invoke-Compose -Arguments @('run', '-d', '--name', $helper, '--no-deps', 'api', 'sleep', '300')
            Invoke-Docker -Arguments @('cp', (Join-Path $source 'environments.tar.gz'), "${helper}:/tmp/environments.tar.gz")
            Invoke-Docker -Arguments @('exec', $helper, 'tar', '-xzf', '/tmp/environments.tar.gz', '-C', '/app/data/environments')
        } finally { & docker rm -f $helper 2>$null | Out-Null }
        Write-Host '独立实例恢复完成。核对 Origin 与端口后执行 start。'
    }
    'upgrade' {
        if (-not $Image) { throw '升级需要 -Image 指定新发布摘要。' }
        if ($Image -notmatch '^ghcr\.io/mml665/agenteval@sha256:[a-f0-9]{64}$') { throw '新镜像必须固定到发布摘要。' }
        # Take a consistent full backup before changing the running release.
        & $PSCommandPath -Action backup -Directory $releaseRoot -Instance $Instance -Backup $Backup
        if (-not $?) { throw '备份失败，升级已停止。' }
        Invoke-Docker -Arguments @('pull', $Image)
        $oldImage = $settings.AGENTEVAL_IMAGE
        Invoke-Compose -Arguments @('stop', 'worker', 'dispatcher', 'api')
        Set-Image $Image
        try {
            Invoke-Compose -Arguments @('run', '--rm', '--no-deps', 'api', 'python', '-m', 'agenteval', 'init-db')
            Invoke-Compose -Arguments @('up', '-d', '--wait', '--wait-timeout', '180')
        } catch {
            Set-Image $oldImage
            throw '升级失败，已恢复旧镜像配置。数据库可能已迁移，请依手册在独立实例恢复升级前备份后切换流量。'
        }
    }
}
