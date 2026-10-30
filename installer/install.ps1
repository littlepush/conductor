# install.ps1 - user-level installer for podium / baton (Windows).
#
# Usage (run inside the extracted release package, which must contain
# podium.exe / baton.exe / musical\ and this script):
#     .\install.ps1                                              # fresh install (warns if no credentials)
#     .\install.ps1 -AuthUser alice -AuthPassword *** -ApiToken tok123
#     .\install.ps1 -HomeDir "$env:USERPROFILE\.conductor\podium" -Port 4099
#     .\install.ps1 -AppendPath                                  # add %USERPROFILE%\.local\bin to the user PATH
#
# Notes:
# - No admin rights needed: binaries go to %USERPROFILE%\.local\bin, data to -HomeDir,
#   and the service is a logon-triggered scheduled task ConductorPodium
#   (no native Windows service);
# - Idempotent: re-running stops the old task first and overwrites everything
#   (upgrade scenario), leaving .old copies for rollback;
# - Credentials (Basic / API Token) only go into a podium.env file restricted
#   by ACL to the current user and are injected in-process by the launcher;
#   they never appear in the task definition or on any process command line;
# - Install-time verification: the script polls /api/health (up to 30 s) to
#   confirm the service is actually up.
#
# Note: -HomeDir maps to the --home option of the macOS / Linux installer.
# In PowerShell $Home is a read-only automatic variable, so the parameter
# cannot be named Home and -HomeDir is used instead.

[CmdletBinding()]
param(
    # Data root directory (default %USERPROFILE%\.conductor\podium)
    [string]$HomeDir = (Join-Path $env:USERPROFILE '.conductor\podium'),
    # Service listen port
    [int]$Port = 4099,
    # Basic auth user (prompted interactively when omitted, Enter to skip)
    [string]$AuthUser = '',
    # Basic auth password (prompted interactively with hidden input when omitted)
    [string]$AuthPassword = '',
    # API token (prompted interactively when omitted, Enter to skip)
    [string]$ApiToken = '',
    # Append %USERPROFILE%\.local\bin to the user PATH
    [switch]$AppendPath
)

$ErrorActionPreference = 'Stop'

$TaskName = 'ConductorPodium'
$BinDir = Join-Path $env:USERPROFILE '.local\bin'
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$EnvFile = Join-Path $HomeDir 'podium.env'
$LauncherTarget = Join-Path $HomeDir 'podium-start.ps1'

function Write-Step([string]$Text) {
    Write-Host ""
    Write-Host "==> $Text"
}

function Test-Health {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
        return $resp.status -eq 'ok'
    } catch {
        return $false
    }
}

function Test-OwnServiceRunning {
    # The service managed by this script = scheduled task registered and the
    # launcher process running
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) { return $false }
    $launcher = Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*$LauncherTarget*" }
    return $null -ne $launcher
}

function Stop-OwnService {
    & schtasks.exe /End /TN $TaskName 2>$null | Out-Null
    # Wait for the launcher and the whole podium process tree to exit
    # (the job object terminates the whole tree)
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $launcher = Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -like "*$LauncherTarget*" }
        if ($null -eq $launcher) { return }
        Start-Sleep -Milliseconds 300
    }
}

# ---------------------------------------------------------------------------
# Step 1: environment check (package integrity, port ownership, interactive
# credential prompts)
# ---------------------------------------------------------------------------

Write-Step '1/8 Environment check'

if ($Port -lt 1 -or $Port -gt 65535) {
    throw "--port out of range (1-65535): $Port"
}

$podiumSrc = Join-Path $ScriptDir 'podium.exe'
if (-not (Test-Path $podiumSrc)) { $podiumSrc = Join-Path $ScriptDir 'podium' }
$batonSrc = Join-Path $ScriptDir 'baton.exe'
if (-not (Test-Path $batonSrc)) { $batonSrc = Join-Path $ScriptDir 'baton' }
if (-not (Test-Path $podiumSrc)) { throw "podium binary not found in this package (run inside the extracted release package)" }
if (-not (Test-Path $batonSrc)) { throw "baton binary not found in this package (run inside the extracted release package)" }
if (-not (Test-Path (Join-Path $ScriptDir 'musical\index.html'))) { throw "musical\index.html not found in this package; package is incomplete" }

$oldVersion = ''
if (Test-Health) {
    if (Test-OwnServiceRunning) {
        Write-Host 'An old instance managed by this script is running (upgrade / re-run); stopping the old task first'
        $oldVersion = (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2).version
        Stop-OwnService
        if (Test-Health) { throw 'Old task ended but the port still answers; inspect the process on 127.0.0.1 manually' }
    } else {
        throw "127.0.0.1:$Port already serves another non-podium process; installation blocked.
Free the port first (pick another one with -Port, or stop the other service and retry).
This script never touches foreign processes."
    }
} else {
    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        throw "127.0.0.1:$Port is occupied without a podium health answer; a foreign process is suspected.
Free the port first, or pick another one with -Port."
    }
}
Write-Host "Port $Port is available"

# Credentials: when not fully given on the command line and running
# interactively, prompt one by one (each prompt can be skipped with Enter)
if ([Environment]::UserInteractive -and -not $AuthUser -and -not $AuthPassword -and -not $ApiToken) {
    $AuthUser = Read-Host 'Optional: Basic auth user (Enter to skip)'
}
if ($AuthUser -and -not $AuthPassword) {
    $sec = Read-Host 'Basic auth password (input hidden)' -AsSecureString
    $AuthPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
}
if (-not $ApiToken) {
    $ApiToken = Read-Host 'Optional: API token (Enter to skip)'
}
if ($AuthUser -and -not $AuthPassword) { throw '-AuthUser given without -AuthPassword, and no interactive input possible' }
if (-not $AuthUser -and $AuthPassword) { throw '-AuthPassword given without -AuthUser' }
if ($AuthUser) { Write-Host 'Credentials: Basic auth configured' }
elseif ($ApiToken) { Write-Host 'Credentials: API token configured' }
else { Write-Host 'Credentials: none (a risk warning is printed after installation)' }

# ---------------------------------------------------------------------------
# Step 2: deploy binaries to %USERPROFILE%\.local\bin (previous copies are
# kept as .old for rollback)
# ---------------------------------------------------------------------------

Write-Step "2/8 Deploy binaries to $BinDir"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
foreach ($item in @(@($podiumSrc, 'podium.exe'), @($batonSrc, 'baton.exe'))) {
    $target = Join-Path $BinDir $item[1]
    if (Test-Path $target) {
        $oldTarget = "$target.old"
        if (Test-Path $oldTarget) { Remove-Item -Force $oldTarget }
        try {
            Rename-Item -Path $target -NewName (Split-Path -Leaf $oldTarget)
            Write-Host "Kept previous $(Split-Path -Leaf $target) as $(Split-Path -Leaf $oldTarget) (swap back manually to roll back)"
        } catch {
            Write-Host "Previous $target is in use and cannot be kept; overwriting directly"
        }
    }
    Copy-Item -Force $item[0] $target
}

# ---------------------------------------------------------------------------
# Step 3: initialize the data directory
# ---------------------------------------------------------------------------

Write-Step "3/8 Initialize data directory $HomeDir"
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'logs') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'uploads') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'share') | Out-Null

# ---------------------------------------------------------------------------
# Step 4: copy the musical product to share\web (wipe and recreate = full
# refresh) and write the version marker
# ---------------------------------------------------------------------------

Write-Step "4/8 Copy web assets to $(Join-Path $HomeDir 'share\web')"
$webTarget = Join-Path $HomeDir 'share\web'
if (Test-Path $webTarget) { Remove-Item -Recurse -Force $webTarget }
Copy-Item -Recurse (Join-Path $ScriptDir 'musical') $webTarget

$podiumNewVersion = 'unknown'
try {
    $podiumNewVersion = (& (Join-Path $BinDir 'podium.exe') --version 2>$null | Select-Object -Last 1) -replace '^podium\s+', ''
} catch { }
$musicalVersion = 'unknown'
$mvFile = Join-Path $ScriptDir 'musical\.musical-version'
if (Test-Path $mvFile) { $musicalVersion = (Get-Content $mvFile -TotalCount 1) }
Set-Content -Path (Join-Path $webTarget '.podium-web-version') -Value @(
    "podium $podiumNewVersion", "musical $musicalVersion")
Write-Host "Version marker: podium $podiumNewVersion / musical $musicalVersion"

# ---------------------------------------------------------------------------
# Step 5: write the credential file podium.env (ACL restricted to the current
# user) including the port
# ---------------------------------------------------------------------------

Write-Step '5/8 Write credential file podium.env (current user only)'
if (Test-Path $EnvFile) { Remove-Item -Force $EnvFile }
$envLines = @("PODIUM_PORT=`"$Port`"")
if ($AuthUser) { $envLines += "PODIUM_AUTH_USER=`"$( $AuthUser -replace '\\', '\\' -replace '"', '\"' )`"" }
if ($AuthPassword) { $envLines += "PODIUM_AUTH_PASSWORD=`"$( $AuthPassword -replace '\\', '\\' -replace '"', '\"' )`"" }
if ($ApiToken) { $envLines += "PODIUM_API_TOKEN=`"$( $ApiToken -replace '\\', '\\' -replace '"', '\"' )`"" }
# utf8 encoding: Basic passwords / tokens may contain non-ASCII characters and
# an ascii encoding would silently replace them with ? causing permanent 401s;
# the utf8 encoding in PowerShell 5.1 carries a BOM, which Get-Content detects
# and decodes correctly (the read logic in podium-start.ps1 tolerates a
# leftover BOM on the first line, see that file for details)
Set-Content -Path $EnvFile -Value $envLines -Encoding utf8

# Drop inheritance and remove all existing rules, keeping only the current
# user, so the credentials are visible to no one else
$acl = Get-Acl $EnvFile
$acl.SetAccessRuleProtection($true, $false)
foreach ($rule in @($acl.Access)) { $acl.RemoveAccessRule($rule) | Out-Null }
$currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$allowRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
    $currentUser, 'Read,Write', 'Allow')
$acl.AddAccessRule($allowRule)
Set-Acl -Path $EnvFile -AclObject $acl
Write-Host "Credentials and port written to $EnvFile (ACL: current user only)"

# ---------------------------------------------------------------------------
# Step 6: deploy the launcher and register the scheduled task (credentials
# stay out of the task definition and out of every command line)
# ---------------------------------------------------------------------------

Write-Step '6/8 Deploy launcher and register scheduled task ConductorPodium'
Copy-Item -Force (Join-Path $ScriptDir 'podium-start.ps1') $LauncherTarget
# Trigger on logon; /F overwrites an existing task of the same name (idempotent);
# /RL LIMITED runs with normal privileges (no admin)
$taskCmd = 'powershell.exe -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $LauncherTarget + '"'
& schtasks.exe /Create /F /TN $TaskName /SC ONLOGON /RL LIMITED /TR "`"$taskCmd`"" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks /Create failed (exit code $LASTEXITCODE)" }
Write-Host "Scheduled task registered: $TaskName (triggered on logon, hidden window)"

# ---------------------------------------------------------------------------
# Step 7: start the service
# ---------------------------------------------------------------------------

Write-Step '7/8 Start service'
& schtasks.exe /Run /TN $TaskName | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks /Run failed (exit code $LASTEXITCODE)" }

# ---------------------------------------------------------------------------
# Step 8: install-time verification (poll /api/health up to 30 s) and result
# ---------------------------------------------------------------------------

Write-Step '8/8 Verify service'
$verified = $false
for ($i = 0; $i -lt 30; $i++) {
    if (Test-Health) { $verified = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $verified) {
    throw "Service registered but no health answer within 30 s. Inspect: log $(Join-Path $HomeDir 'logs\podium.log')"
}

Write-Host ''
Write-Host 'Installation complete:'
Write-Host "  Service: scheduled task $TaskName (schtasks /Query /TN $TaskName)"
Write-Host "  Web UI: http://127.0.0.1:$Port/web/"
Write-Host "  Data directory: $HomeDir"
if ($oldVersion) { Write-Host "  Version: $oldVersion -> $podiumNewVersion" }
else { Write-Host "  Version: $podiumNewVersion" }

if (-not $AuthUser -and -not $ApiToken) {
    Write-Host ''
    Write-Host '=========================================='
    Write-Host 'WARNING: no credentials configured for this install'
    Write-Host "  The service allows all requests on 0.0.0.0:$Port,"
    Write-Host '  and the terminal channel /ws/terminal lets anyone'
    Write-Host '  who can connect execute commands.'
    Write-Host '  To add credentials later, re-run this script with'
    Write-Host '  -AuthUser / -AuthPassword / -ApiToken.'
    Write-Host '=========================================='
}

if ($AppendPath) {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($userPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable('Path', "$userPath;$BinDir", 'User')
        Write-Host "Appended $BinDir to the user PATH (takes effect in new terminals)"
    } else {
        Write-Host "User PATH already contains $BinDir; skipping"
    }
}
