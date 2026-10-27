# install.ps1 — podium / baton 用户级安装脚本（Windows）
#
# 用法（在发布包解压后的目录里执行，包内应有 podium.exe / baton.exe / web/ 与本脚本）：
#     .\install.ps1                                              # 全新安装（无凭证时输出警告）
#     .\install.ps1 -AuthUser alice -AuthPassword *** -ApiToken tok123
#     .\install.ps1 -HomeDir "$env:USERPROFILE\.conductor\podium" -Port 4099
#     .\install.ps1 -AppendPath                                  # 把 %USERPROFILE%\.local\bin 追加进用户 PATH
#
# 说明：
# - 全程不需要管理员权限：二进制装到 %USERPROFILE%\.local\bin，数据放 -HomeDir，
#   服务注册为「登录时触发」的计划任务 ConductorPodium（不做原生 Windows 服务）；
# - 幂等：重复执行会先停掉旧任务再覆盖安装（升级场景），不会产生重复任务；
# - 凭证（Basic / API Token）只写进 ACL 限当前用户的 podium.env，由启动器在进程内注入，
#   不出现在任务定义和任何进程命令行里；
# - 安装即验证：脚本会轮询 /api/health（最多 30 秒）确认服务真正起来了。
#
# 注意：-HomeDir 对应 macOS / Linux 安装脚本的 --home 参数；PowerShell 里 $Home 是
# 系统只读变量，参数名不能用 Home，所以用 -HomeDir。

[CmdletBinding()]
param(
    # 数据根目录（默认 %USERPROFILE%\.conductor\podium）
    [string]$HomeDir = (Join-Path $env:USERPROFILE '.conductor\podium'),
    # 服务监听端口
    [int]$Port = 4099,
    # Basic 鉴权账号（缺省时交互式询问，可回车跳过）
    [string]$AuthUser = '',
    # Basic 鉴权密码（缺省时交互式询问，关闭回显）
    [string]$AuthPassword = '',
    # API Token（缺省时交互式询问，可回车跳过）
    [string]$ApiToken = '',
    # 自动把 %USERPROFILE%\.local\bin 追加进用户 PATH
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
    # 本脚本管理的服务 = 计划任务已注册且启动器进程在跑
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) { return $false }
    $launcher = Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -like "*$LauncherTarget*" }
    return $null -ne $launcher
}

function Stop-OwnService {
    & schtasks.exe /End /TN $TaskName 2>$null | Out-Null
    # 等启动器与 podium 进程树真正退出（作业对象会整树终止）
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $launcher = Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.CommandLine -like "*$LauncherTarget*" }
        if ($null -eq $launcher) { return }
        Start-Sleep -Milliseconds 300
    }
}

# ---------------------------------------------------------------------------
# 步骤 1：环境检查（发布包完整性、端口占用与身份判定、交互式询问凭证）
# ---------------------------------------------------------------------------

Write-Step '1/8 环境检查'

if ($Port -lt 1 -or $Port -gt 65535) {
    throw "--port 超出范围（1-65535）：$Port"
}

$podiumSrc = Join-Path $ScriptDir 'podium.exe'
if (-not (Test-Path $podiumSrc)) { $podiumSrc = Join-Path $ScriptDir 'podium' }
$batonSrc = Join-Path $ScriptDir 'baton.exe'
if (-not (Test-Path $batonSrc)) { $batonSrc = Join-Path $ScriptDir 'baton' }
if (-not (Test-Path $podiumSrc)) { throw "发布包里找不到 podium 二进制（本脚本应与 podium 同目录）" }
if (-not (Test-Path $batonSrc)) { throw "发布包里找不到 baton 二进制（本脚本应与 baton 同目录）" }
if (-not (Test-Path (Join-Path $ScriptDir 'web\index.html'))) { throw "发布包里找不到 web\index.html，包不完整" }

$oldVersion = ''
if (Test-Health) {
    if (Test-OwnServiceRunning) {
        Write-Host '检测到本脚本管理的旧实例正在运行（升级 / 重跑场景），先停止旧任务再继续安装'
        $oldVersion = (Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2).version
        Stop-OwnService
        if (Test-Health) { throw '旧任务已结束但端口仍被应答，请人工确认 127.0.0.1 上的进程' }
    } else {
        throw "127.0.0.1:$Port 已有其他服务在运行且不是本脚本安装的，安装已阻断。
请先处理占用端口的进程（例如换个端口用 -Port 安装，或停止对方服务后重试）。
本脚本不会动外来进程。"
    }
} else {
    $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listener) {
        throw "127.0.0.1:$Port 已被占用且没有 podium 的健康应答，疑似外来进程。
请先释放端口，或换个端口用 -Port 安装。"
    }
}
Write-Host "端口 $Port 可用"

# 凭证：命令行没给全且是交互式终端时，逐个询问（均可回车跳过）
if ([Environment]::UserInteractive -and -not $AuthUser -and -not $AuthPassword -and -not $ApiToken) {
    $AuthUser = Read-Host '可选：Basic 鉴权账号（回车跳过）'
}
if ($AuthUser -and -not $AuthPassword) {
    $sec = Read-Host 'Basic 鉴权密码（输入时不显示）' -AsSecureString
    $AuthPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR(
        [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
}
if (-not $ApiToken) {
    $ApiToken = Read-Host '可选：API Token（回车跳过）'
}
if ($AuthUser -and -not $AuthPassword) { throw '已提供 -AuthUser 但未提供 -AuthPassword，且无法交互输入' }
if (-not $AuthUser -and $AuthPassword) { throw '已提供 -AuthPassword 但未提供 -AuthUser' }
if ($AuthUser) { Write-Host '凭证：Basic 鉴权已配置' }
elseif ($ApiToken) { Write-Host '凭证：API Token 已配置' }
else { Write-Host '凭证：未配置（安装完成后会打印风险提示）' }

# ---------------------------------------------------------------------------
# 步骤 2：部署二进制到 %USERPROFILE%\.local\bin（覆盖前留 .old 供回退）
# ---------------------------------------------------------------------------

Write-Step "2/8 部署二进制到 $BinDir"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
foreach ($item in @(@($podiumSrc, 'podium.exe'), @($batonSrc, 'baton.exe'))) {
    $target = Join-Path $BinDir $item[1]
    if (Test-Path $target) {
        $oldTarget = "$target.old"
        if (Test-Path $oldTarget) { Remove-Item -Force $oldTarget }
        try {
            Rename-Item -Path $target -NewName (Split-Path -Leaf $oldTarget)
            Write-Host "已保留旧版 $(Split-Path -Leaf $target) 为 $(Split-Path -Leaf $oldTarget)（回退时手动改回即可）"
        } catch {
            Write-Host "旧文件 $target 被占用无法留档，直接覆盖"
        }
    }
    Copy-Item -Force $item[0] $target
}

# ---------------------------------------------------------------------------
# 步骤 3：初始化数据目录
# ---------------------------------------------------------------------------

Write-Step "3/8 初始化数据目录 $HomeDir"
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'logs') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'uploads') | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $HomeDir 'share') | Out-Null

# ---------------------------------------------------------------------------
# 步骤 4：复制 web 资产到 share\web（清空重建 = 覆盖式刷新），写版本标记
# ---------------------------------------------------------------------------

Write-Step "4/8 复制 web 资产到 $(Join-Path $HomeDir 'share\web')"
$webTarget = Join-Path $HomeDir 'share\web'
if (Test-Path $webTarget) { Remove-Item -Recurse -Force $webTarget }
Copy-Item -Recurse (Join-Path $ScriptDir 'web') $webTarget

$podiumNewVersion = 'unknown'
try {
    $podiumNewVersion = (& (Join-Path $BinDir 'podium.exe') --version 2>$null | Select-Object -Last 1) -replace '^podium\s+', ''
} catch { }
$musicalVersion = 'unknown'
$mvFile = Join-Path $ScriptDir 'web\.musical-version'
if (Test-Path $mvFile) { $musicalVersion = (Get-Content $mvFile -TotalCount 1) }
Set-Content -Path (Join-Path $webTarget '.podium-web-version') -Value @(
    "podium $podiumNewVersion", "musical $musicalVersion")
Write-Host "版本标记：podium $podiumNewVersion / musical $musicalVersion"

# ---------------------------------------------------------------------------
# 步骤 5：生成凭证文件 podium.env（ACL 限当前用户），并写入端口
# ---------------------------------------------------------------------------

Write-Step '5/8 生成凭证文件 podium.env（仅当前用户可读写）'
if (Test-Path $EnvFile) { Remove-Item -Force $EnvFile }
$envLines = @("PODIUM_PORT=`"$Port`"")
if ($AuthUser) { $envLines += "PODIUM_AUTH_USER=`"$( $AuthUser -replace '\\', '\\' -replace '"', '\"' )`"" }
if ($AuthPassword) { $envLines += "PODIUM_AUTH_PASSWORD=`"$( $AuthPassword -replace '\\', '\\' -replace '"', '\"' )`"" }
if ($ApiToken) { $envLines += "PODIUM_API_TOKEN=`"$( $ApiToken -replace '\\', '\\' -replace '"', '\"' )`"" }
# utf8 编码：Basic 密码 / Token 可能含中文等非 ASCII 字符，ascii 编码会静默
# 替换成 ? 导致永远 401；PowerShell 5.1 的 utf8 带 BOM，Get-Content 能自动
# 识别 BOM 并正确解码（podium-start.ps1 的读取逻辑兼容，见该文件说明）
Set-Content -Path $EnvFile -Value $envLines -Encoding utf8

# 移除继承并清掉所有现有授权，只保留当前用户，保证凭证只对本用户可见
$acl = Get-Acl $EnvFile
$acl.SetAccessRuleProtection($true, $false)
foreach ($rule in @($acl.Access)) { $acl.RemoveAccessRule($rule) | Out-Null }
$currentUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$allowRule = New-Object System.Security.AccessControl.FileSystemAccessRule(
    $currentUser, 'Read,Write', 'Allow')
$acl.AddAccessRule($allowRule)
Set-Acl -Path $EnvFile -AclObject $acl
Write-Host "凭证与端口已写入 $EnvFile（ACL 仅当前用户）"

# ---------------------------------------------------------------------------
# 步骤 6：部署启动器、注册计划任务（凭证不进任务定义、不进任何命令行）
# ---------------------------------------------------------------------------

Write-Step '6/8 部署启动器并生成计划任务 ConductorPodium'
Copy-Item -Force (Join-Path $ScriptDir 'podium-start.ps1') $LauncherTarget
# 登录时触发，/F 覆盖同名任务保证幂等；/RL LIMITED 表示以普通权限运行（不要管理员）
$taskCmd = 'powershell.exe -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $LauncherTarget + '"'
& schtasks.exe /Create /F /TN $TaskName /SC ONLOGON /RL LIMITED /TR "`"$taskCmd`"" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks /Create 失败（退出码 $LASTEXITCODE）" }
Write-Host "计划任务已注册：$TaskName（登录时触发，隐藏窗口运行）"

# ---------------------------------------------------------------------------
# 步骤 7：启动服务
# ---------------------------------------------------------------------------

Write-Step '7/8 启动服务'
& schtasks.exe /Run /TN $TaskName | Out-Null
if ($LASTEXITCODE -ne 0) { throw "schtasks /Run 失败（退出码 $LASTEXITCODE）" }

# ---------------------------------------------------------------------------
# 步骤 8：安装即验证（轮询 /api/health 最多 30 秒），输出结果
# ---------------------------------------------------------------------------

Write-Step '8/8 验证服务'
$verified = $false
for ($i = 0; $i -lt 30; $i++) {
    if (Test-Health) { $verified = $true; break }
    Start-Sleep -Seconds 1
}
if (-not $verified) {
    throw "服务已注册但 30 秒内健康检查无应答。排查：日志 $(Join-Path $HomeDir 'logs\podium.log')"
}

Write-Host ''
Write-Host '安装完成：'
Write-Host "  服务：计划任务 $TaskName（schtasks /Query /TN $TaskName 查看）"
Write-Host "  界面：http://127.0.0.1:$Port/web/"
Write-Host "  数据目录：$HomeDir"
if ($oldVersion) { Write-Host "  版本：$oldVersion -> $podiumNewVersion" }
else { Write-Host "  版本：$podiumNewVersion" }

if (-not $AuthUser -and -not $ApiToken) {
    Write-Host ''
    Write-Host '=========================================='
    Write-Host '警告：本次安装未配置任何凭证（Basic / API Token）'
    Write-Host "  服务将对监听地址 0.0.0.0:$Port 放行所有请求，"
    Write-Host '  终端通道 /ws/terminal 允许任何能连上的人执行命令。'
    Write-Host '  如需补配凭证，重新执行本脚本并带上'
    Write-Host '  -AuthUser / -AuthPassword / -ApiToken 即可。'
    Write-Host '=========================================='
}

if ($AppendPath) {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($userPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable('Path', "$userPath;$BinDir", 'User')
        Write-Host "已把 $BinDir 追加进用户 PATH（重开终端后生效）"
    } else {
        Write-Host "用户 PATH 已包含 $BinDir，跳过追加"
    }
}
