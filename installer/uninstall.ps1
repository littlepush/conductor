# uninstall.ps1 - user-level uninstaller for podium / baton (Windows).
#
# Usage:
#     .\uninstall.ps1                   # stop and delete the scheduled task; keep data
#     .\uninstall.ps1 -RemoveBinaries   # also remove podium / baton from %USERPROFILE%\.local\bin
#     .\uninstall.ps1 -Purge            # also delete the whole data directory
#                                       # (asks for confirmation first)
#
# Notes:
# - By default only the task and its config are removed; the database, logs
#   and share\web are always kept, to prevent accidental data loss;
# - The data directory location is discovered from the scheduled task's
#   launch command first (works for custom -HomeDir installs), falling back
#   to the default %USERPROFILE%\.conductor\podium.

[CmdletBinding()]
param(
    # Also remove podium / baton from %USERPROFILE%\.local\bin (kept by default)
    [switch]$RemoveBinaries,
    # Delete the whole data directory (kept by default; asks for confirmation first)
    [switch]$Purge
)

$ErrorActionPreference = 'Stop'

$TaskName = 'ConductorPodium'
$BinDir = Join-Path $env:USERPROFILE '.local\bin'
$DefaultHome = Join-Path $env:USERPROFILE '.conductor\podium'

# Discover the data directory from the scheduled task's launch command (the
# launcher lives directly in $PODIUM_HOME)
function Find-HomeDir {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -ne $task) {
        $cmd = $task.Actions[0].Execute + ' ' + $task.Actions[0].Arguments
        if ($cmd -match '-File\s+"([^"]+)\\podium-start\.ps1"') {
            return $Matches[1]
        }
    }
    return $DefaultHome
}

$homeDir = Find-HomeDir

Write-Host "==> Stop and delete scheduled task $TaskName"
& schtasks.exe /End /TN $TaskName 2>$null | Out-Null
& schtasks.exe /Delete /F /TN $TaskName 2>$null | Out-Null
Write-Host 'Scheduled task removed'

if ($RemoveBinaries) {
    Write-Host '==> Remove binaries (-RemoveBinaries)'
    foreach ($name in @('podium.exe', 'podium.exe.old', 'podium', 'podium.old', 'baton.exe', 'baton.exe.old', 'baton', 'baton.old')) {
        $f = Join-Path $BinDir $name
        if (Test-Path $f) {
            Remove-Item -Force $f
            Write-Host "Removed $f"
        }
    }
} else {
    Write-Host "==> Binaries kept (default): podium / baton under $BinDir are kept; clean them up manually if not needed"
}

if ($Purge) {
    Write-Host '==> Delete data directory (-Purge)'
    $answer = Read-Host "Delete the whole data directory $homeDir ? This cannot be undone, type yes to continue"
    if ($answer -ne 'yes') {
        Write-Host 'Cancelled; data directory kept.'
    } else {
        Remove-Item -Recurse -Force $homeDir
        Write-Host "Deleted $homeDir"
    }
} else {
    Write-Host "==> Data directory kept (default): $homeDir (database, logs, share\web)"
    Write-Host '    Add -Purge to delete it once you are sure it is no longer needed'
}

Write-Host ''
Write-Host 'Uninstall complete.'
