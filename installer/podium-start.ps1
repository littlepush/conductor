# podium-start.ps1 — podium 服务启动器（Windows，由计划任务 ConductorPodium 启动）
#
# 职责（安装时由 install.ps1 复制到 $PODIUM_HOME 下，不要手工执行）：
# 1. 读取同目录的 podium.env（ACL 限当前用户），在自身进程内注入凭证与端口；
# 2. 显式注入 PODIUM_BATON_EXEC 绝对路径（计划任务环境不读用户 profile）；
# 3. 隐藏窗口启动 podium.exe，命令行只有 --home / --webroot / --port，不含任何凭证；
# 4. Wait-Process 保持自身与 podium 的父子关系：任务计划程序把任务进程放进作业对象，
#    schtasks /End 结束任务时会终止整棵进程树，启动器与 podium 一并退出，不留孤儿进程。
#
# 限制（与 install.ps1 输出口径一致）：计划任务不自动重启失败的进程，
# 且 /End 是作业对象直接终止，没有优雅停止信号（SQLite WAL 崩溃安全，数据不受损）。

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# 启动器就放在 $PODIUM_HOME 里，脚本所在目录即数据目录
$homeDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$envFile = Join-Path $homeDir 'podium.env'

if (Test-Path $envFile) {
    foreach ($line in (Get-Content $envFile)) {
        # 行首的 \uFEFF? 是对 UTF-8 BOM 的兼容：install.ps1 用 utf8 编码写出的
        # 文件在 PowerShell 5.1 下带 BOM，Get-Content 读入时通常会剥掉 BOM，
        # 这里再容忍一次，防止个别读取路径把 BOM 留在行首导致首行解析失败
        if ($line -match '^\uFEFF?\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $name = $Matches[1]
            $value = $Matches[2]
            # 去掉两端空白与成对的双引号，还原被转义的 \" 和 \\
            $value = $value.Trim()
            if ($value.Length -ge 2 -and $value.StartsWith('"') -and $value.EndsWith('"')) {
                $value = $value.Substring(1, $value.Length - 2) -replace '\\"', '"' -replace '\\\\', '\'
            }
            Set-Item -Path "Env:$name" -Value $value
        }
    }
}

# 服务环境的 PATH 不读用户 profile，agent 命令行程序靠用户 PATH 查找；
# 用 setx 追加过用户 PATH 后，登录会话的 PATH 已包含，这里不再额外处理。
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
