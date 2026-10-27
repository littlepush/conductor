# uninstall.ps1 — podium / baton 用户级卸载脚本（Windows）
#
# 用法：
#     .\uninstall.ps1                   # 停任务、删计划任务，数据目录保留
#     .\uninstall.ps1 -RemoveBinaries   # 连同删除 %USERPROFILE%\.local\bin 下的 podium / baton
#     .\uninstall.ps1 -Purge            # 删除整个数据目录（执行前二次确认）
#
# 说明：
# - 默认只清任务与配置，数据库、日志、share\web 一律保留，防止误删数据；
# - 数据目录的位置优先从计划任务的启动命令里反查（自定义 -HomeDir 安装也能正确卸载），
#   查不到时退回默认值 %USERPROFILE%\.conductor\podium。

[CmdletBinding()]
param(
    # 连同删除 %USERPROFILE%\.local\bin 下的 podium / baton（默认保留）
    [switch]$RemoveBinaries,
    # 删除整个数据目录（默认保留；执行前二次确认）
    [switch]$Purge
)

$ErrorActionPreference = 'Stop'

$TaskName = 'ConductorPodium'
$BinDir = Join-Path $env:USERPROFILE '.local\bin'
$DefaultHome = Join-Path $env:USERPROFILE '.conductor\podium'

# 从计划任务的启动命令里反查数据目录（启动器就放在 $PODIUM_HOME 下）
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

Write-Host "==> 停止并注销计划任务 $TaskName"
& schtasks.exe /End /TN $TaskName 2>$null | Out-Null
& schtasks.exe /Delete /F /TN $TaskName 2>$null | Out-Null
Write-Host '计划任务已注销'

if ($RemoveBinaries) {
    Write-Host '==> 删除二进制（-RemoveBinaries）'
    foreach ($name in @('podium.exe', 'podium.exe.old', 'podium', 'podium.old', 'baton.exe', 'baton.exe.old', 'baton', 'baton.old')) {
        $f = Join-Path $BinDir $name
        if (Test-Path $f) {
            Remove-Item -Force $f
            Write-Host "已删除 $f"
        }
    }
} else {
    Write-Host "==> 保留二进制（默认）：$BinDir 下的 podium / baton 未删除，如不需要请手动清理"
}

if ($Purge) {
    Write-Host '==> 删除数据目录（-Purge）'
    $answer = Read-Host "确认删除整个数据目录 $homeDir ？该操作不可恢复，输入 yes 继续"
    if ($answer -ne 'yes') {
        Write-Host '已取消删除，数据目录保留。'
    } else {
        Remove-Item -Recurse -Force $homeDir
        Write-Host "已删除 $homeDir"
    }
} else {
    Write-Host "==> 数据目录保留（默认）：$homeDir（含数据库、日志、share\web）"
    Write-Host '    如确认不再需要，加 -Purge 参数删除'
}

Write-Host ''
Write-Host '卸载完成。'
