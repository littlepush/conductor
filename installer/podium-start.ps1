# podium-start.ps1 - podium service launcher (Windows, started by the
# ConductorPodium scheduled task).
#
# Responsibilities (copied to $PODIUM_HOME by install.ps1 at install time;
# do not run by hand):
# 1. Read podium.env from the same directory (ACL restricted to the current
#    user) and inject credentials and the port into this process;
# 2. Inject the absolute PODIUM_BATON_EXEC path explicitly (the scheduled
#    task environment does not read the user profile);
# 3. Start podium.exe with a hidden window; the command line only carries
#    --home / --webroot / --port and no credentials;
# 4. Wait-Process keeps this process a parent of podium: the task scheduler
#    puts the task process into a job object, so schtasks /End terminates the
#    whole process tree (launcher and podium exit together, no orphans).
#
# Limitations (same as install.ps1 prints): a scheduled task does not restart
# a failed process, and /End terminates via the job object with no graceful
# shutdown signal (SQLite WAL is crash-safe, data is not corrupted).

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# The launcher lives directly in $PODIUM_HOME: the script directory is the data directory
$homeDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $homeDir 'podium.env'

if (Test-Path $envFile) {
    foreach ($line in (Get-Content $envFile)) {
        # The leading \uFEFF? tolerates a UTF-8 BOM: install.ps1 writes the
        # file with utf8 encoding, which carries a BOM under PowerShell 5.1;
        # Get-Content usually strips the BOM, and this guards against read
        # paths that leave it on the first line and break the parse
        if ($line -match '^\uFEFF?\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $name = $Matches[1]
            $value = $Matches[2]
            # Trim surrounding whitespace and paired double quotes, undoing
            # the escaped \" and \\
            $value = $value.Trim()
            if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
                $value = $value.Substring(1, $value.Length - 2) -replace '\\"', '"' -replace '\\\\', '\'
            }
            Set-Item -Path "Env:$name" -Value $value
        }
    }
}

# The service environment does not read the user profile; agent command-line
# tools are found through the user PATH, which already contains this entry
# once setx has appended it to the user PATH in the logon session.
$binDir = Join-Path $env:USERPROFILE '.local\bin'

$baton = Join-Path $binDir 'baton.exe'
if (-not (Test-Path $baton)) { $baton = Join-Path $binDir 'baton' }
$env:PODIUM_BATON_EXEC = $baton

$port = $env:PODIUM_PORT
if (-not $port) { $port = '4099' }

$podium = Join-Path $binDir 'podium.exe'
if (-not (Test-Path $podium)) { $podium = Join-Path $binDir 'podium' }

$webroot = Join-Path $homeDir 'share\web'

$arguments = @(
    'serve',
    '--home', "`"$homeDir`"",
    '--webroot', "`"$webRoot`"",
    '--port', "`"$port`""
)

$process = Start-Process -FilePath $podium -ArgumentList $arguments `
    -WindowStyle Hidden -WorkingDirectory $homeDir -PassThru
Wait-Process -Id $process.Id
