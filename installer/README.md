# installer — podium 安装与卸载脚本

> **macOS 已改用 DMG 安装**：macOS 用户请下载 `Conductor-<版本>-macos-<架构>.dmg`，
> 拖入应用程序即用（见 [stand/README.md](../stand/README.md)）。本目录的
> `install.sh` / `uninstall.sh` **只服务 Linux**——在 macOS 上运行会明确报错退出并
> 提示使用 DMG。Linux（tar.gz + install.sh）与 Windows（zip + 计划任务）流程不变。

本目录是 podium 正式安装方案的脚本源码，发布时随发布包分发（见仓库根目录
`podium.spec` / `baton.spec` 与发布包组装流程）。发布包解压后的结构：

```
conductor-<版本>-<平台>-<架构>/
├── podium/             # PyInstaller onedir 应用目录（可执行文件在 podium/podium；Windows 为 podium/podium.exe；不内嵌 musical）
├── baton/              # onedir 应用目录（可执行文件在 baton/baton）
├── musical/            # musical 独立产物目录（Web 界面构建产物，含 .musical-version 版本文件）
├── install.sh / uninstall.sh    # Linux（macOS 请使用 DMG，见上方说明）
├── install.ps1 / uninstall.ps1 / podium-start.ps1   # Windows
└── README.txt          # 发布包自带的上手说明（三步：解压 → 安装 → 打开界面）
```

macOS 的发布产物不是这个目录，而是 DMG 镜像（`Conductor-<版本>-macos-<架构>.dmg`，
卷内含 Conductor.app 与「应用程序」替身），由 `stand/scripts/build-app.sh` 产出。

podium 与 baton 用 PyInstaller onedir（目录式）打包：依赖文件直接随目录分发，
运行时不往临时目录解包，`--version` / `-h` 瞬间返回，也不会在系统临时目录
留下 `_MEI*` 残留。

安装做的事（幂等，重复执行安全，可作为升级手段）：环境检查（端口占用身份判定）→
部署应用目录到 `~/.local/lib/conductor` 并在 `~/.local/bin` 建符号链接
（覆盖前留 `.old` 供回退）→
初始化数据目录 → 复制 web 资产到 `<home>/share/web` → 生成凭证载体 → 生成服务配置 →
注册并启动用户级服务 → 轮询 `/api/health` 验证（最多 30 秒）并输出结果。

安装全程不需要管理员权限：全部装在当前用户目录下，服务是用户级服务。

## 发布包组装（make-release.sh）

构建机（装了 uv 与 Node 的开发机）上从构建产物组装发布包：

```
installer/make-release.sh                       # macOS 产出 DMG，Linux 产出 tar.gz
installer/make-release.sh --platform windows    # 交叉组装 Windows 的 zip
```

- macOS：产物为 `dist/Conductor-<版本>-macos-<架构>.dmg`，由
  `stand/scripts/build-app.sh` **从源码全链产出**（baton → podium → musical →
  Swift 编译、.app 组装、签名公证装订、hdiutil 压镜像；必须在 macOS 构建机上执行，
  DMG 架构恒等于构建机架构；构建机需要 uv、Node ≥ 20.19 与 Xcode 命令行工具，
  不需要任何预构建产物）；
- 输入（Linux / Windows；macOS 全链构建不需要）：`dist/podium/`、`dist/baton/`（本机平台的 onedir 应用目录，缺失时报错并提示
  pyinstaller 命令）、`musical/src/conductor/musical/`（musical 构建产物，
  缺失时报错）、本目录的安装脚本；
- `--platform windows` 走交叉组装：脚本与 musical 目录在本机打包成 zip，
  Windows 二进制需要在 Windows 机器上构建后放进 `dist/windows/`
  （可用环境变量 `WINDOWS_DIST_DIR` 改目录）；
- 版本号取根包 `src/conductor/__init__.py` 的 `__version__`（统一版本方案，
  四个包共用一个版本，见根目录 `VERSION.md`），同一版本写入
  `musical/.musical-version`，可用 `--version` 覆盖；
- 输出：`dist/Conductor-<版本>-macos-<架构>.dmg`（macOS）、
  `dist/conductor-<版本>-linux-<架构>.tar.gz`（Linux）或
  `.zip`（Windows）。

## 三平台服务对照

| 项目 | macOS | Linux | Windows |
| --- | --- | --- | --- |
| 服务载体 | Conductor.app 托管子进程 + SMAppService 登录项（见 [stand/README.md](../stand/README.md)） | systemd 用户单元 | 计划任务（登录时触发） |
| 服务名 | 登录项 `org.example.conductor.stand`（Conductor.app，bundle id） | `podium.service` | `ConductorPodium` |
| 配置文件 | `~/.conductor/podium/stand.json`（0600，含凭证） | `~/.config/systemd/user/podium.service` + `<home>/podium.env`（0600，凭证） | 计划任务定义 + `<home>\podium.env`（ACL 限当前用户） + `<home>\podium-start.ps1`（启动器） |
| 开机自启 | SMAppService 登录项（面板开关，系统设置里可管理） | `WantedBy=default.target` | `/SC ONLOGON` |
| 崩溃重启 | 应用内自动重启（1 → 2 → 5 → 10 秒逐次加长） | `Restart=on-failure`，`RestartSec=3` | **不支持**（见下文限制） |
| 状态查看 | 菜单栏面板 | `systemctl --user status podium` | `schtasks /Query /TN ConductorPodium` |
| 停止 / 启动 | 菜单栏面板（或退出应用） | `systemctl --user stop podium` / `start podium` | `schtasks /End /TN ConductorPodium` / `schtasks /Run /TN ConductorPodium` |

macOS 一列的细节（登录环境解析、端口身份判定、只观察模式、退出清理链等）见
[stand/docs/architecture.md](../stand/docs/architecture.md)。

## 安装参数表

Linux 执行 `install.sh`，Windows 执行 `install.ps1`（PowerShell 参数拼写
与 shell 版一一对应，`-HomeDir` 对应 `--home`——PowerShell 里 `$Home` 是系统
只读变量，参数名不能用 `Home`）：

| 参数（sh） | 参数（ps1） | 说明 |
| --- | --- | --- |
| `--home <dir>` | `-HomeDir <dir>` | 数据根目录（默认 `~/.conductor/podium`），写入服务配置 |
| `--port <n>` | `-Port <n>` | 服务监听端口（默认 4099），写入服务配置 |
| `--auth-user <u>` | `-AuthUser <u>` | Basic 鉴权账号；缺省时交互式询问（可跳过） |
| `--auth-password <p>` | `-AuthPassword <p>` | Basic 鉴权密码；缺省时交互式询问（关闭回显） |
| `--api-token <t>` | `-ApiToken <t>` | API Token；缺省时交互式询问（可跳过） |
| `--append-path` | `-AppendPath` | 自动把 `~/.local/bin` 追加进 shell 配置（macOS 默认 PATH 不含该目录时使用；Linux / Windows 通常不需要） |

交互式终端里不带凭证参数运行时，脚本会逐个询问（均可回车跳过）；非交互环境
（如 CI）不给凭证参数即按无凭证安装处理，并在结束时输出醒目警告。

## 卸载参数表

| 参数（sh） | 参数（ps1） | 说明 |
| --- | --- | --- |
| `--remove-binaries` | `-RemoveBinaries` | 连同删除 `~/.local/bin` 下的符号链接与 `~/.local/lib/conductor` 下的应用目录（默认保留） |
| `--purge` | `-Purge` | 删除整个数据目录（默认保留数据；执行前二次确认） |

卸载脚本的数据目录位置优先从现有服务配置里反查（自定义 `--home` 安装也能
正确卸载），查不到时退回默认值。

## 升级

拿到新版本发布包解压后，重新执行安装脚本即可，数据库、日志、上传目录不动：

1. 安装脚本会先识别出本脚本管理的旧实例正在运行，停止旧服务（外来进程占用
   端口会阻断并提示，绝不误停外来进程）；
2. 覆盖 `~/.local/lib/conductor` 下的应用目录并重建 `~/.local/bin` 符号链接
   （旧的留 `.old`，可手动回退）；
3. 清空重建 `<home>/share/web` 并刷新版本标记 `.podium-web-version`；
4. 重新生成服务配置并重启，结束时输出新旧版本对比。

## 凭证存放与安全

- **凭证不进进程命令行**：服务启动命令只有
  `--home / --webroot <home>/share/web / --port <n>`。命令行对同机所有进程可列举
  （Windows 可用 `Get-CimInstance Win32_Process` 验证），不能携带凭证；
- Linux：凭证写 `<home>/podium.env`，权限 0600，由单元文件的 `EnvironmentFile` 读入；
- macOS（DMG 路线，非本目录脚本）：凭证写 `~/.conductor/podium/stand.json`，权限
  0600，由 Conductor.app 读入并经环境变量注入 podium 子进程（见 stand/README）；
- Windows：凭证写 `<home>\podium.env`（ACL 限当前用户），由启动器
  `podium-start.ps1` 在自身进程内注入；任务定义里只有启动器路径，没有凭证；
- **无凭证安装的风险提示**：未配置 Basic / API Token 时，podium 对所有请求放行，
  终端通道 `/ws/terminal` 允许任何能连上的人执行命令。单机本机使用风险可控，
  只要监听地址能被局域网访问，就必须配置凭证。

## Windows 启动器（podium-start.ps1）与计划任务的职责边界

- 计划任务 `ConductorPodium`：只做一件事——登录时以隐藏窗口启动
  `podium-start.ps1`（命令：`powershell.exe -ExecutionPolicy Bypass -WindowStyle
  Hidden -File "<home>\podium-start.ps1"`）；
- 启动器：读 `podium.env` 在进程内注入凭证与端口；显式注入
  `PODIUM_BATON_EXEC` 绝对路径（计划任务环境不读用户 profile，找不到 baton 会导致
  `/api/health` 的 `baton_version` 为空）；隐藏窗口启动 `podium.exe`；最后
  `Wait-Process` 保持父子关系——任务计划程序把任务进程放进作业对象，
  `schtasks /End` 会终止整棵进程树，启动器与 podium 一并退出，不留孤儿进程；
- **Windows 限制**（本期接受）：计划任务不自动重启失败的进程，进程挂掉需手动
  `schtasks /Run` 或重新登录触发；`/End` 是作业对象直接终止，没有优雅停止信号
  （对比 macOS Conductor.app 与 Linux 的 SIGTERM 优雅关停）。SQLite 是 WAL 模式，
  崩溃与直接终止都是崩溃安全，数据不受损。

## PATH 快照约束（重要）

systemd 用户服务不读 `~/.profile`，计划任务环境也不读用户 profile，而 baton
需要 PATH 里的 agent 命令行程序（kimi、opencode、cursor-agent 等）。安装脚本
把**执行安装时的 PATH 快照**写进服务配置（`~` 展开为绝对路径）。

**装了新的 agent 命令行程序后，需要重跑安装脚本刷新 PATH**（升级流程本身也会
重写服务配置，所以随升级自然生效）。macOS 没有这个问题：Conductor.app 每次启动
podium 前重新解析登录 shell 环境，新装的命令行程序重启 podium 即生效（见
stand/README）。

Linux 的 systemd 用户会话默认已含 `~/.local/bin`，一般不需要 `--append-path`；
个别环境不含时可用它追加 shell 配置。Windows 用 `-AppendPath` 追加用户 PATH
（重开终端生效）。

## share/web 职责边界

- `<home>/share/web` 由 podium 管理：安装时从发布包的 `musical/` 目录复制、
  升级时覆盖刷新，里面放 `.podium-web-version` 版本标记。用户手工改这里的文件，
  升级时会被覆盖；
- 要自定义界面，不要把文件放进 `share/web`，而是用 `--webroot` 指向自己的目录
  （本地开发 `uv run podium serve` 走自动探测，也不受影响）；
- 服务配置显式传 `--webroot <home>/share/web`；即使服务配置丢了该参数，
  podium 的自动查找顺序（显式配置 > `$home/share/web` > musical 探测）也能命中。

## 端口占用的身份判定

安装脚本不会盲目报「端口被占用」：

- 端口空闲 → 直接安装；
- 端口有应答且是本脚本注册的服务在运行 → 判定为升级 / 重跑，停止旧服务后继续；
- 端口有应答但不是本脚本的服务，或端口被占用但没有健康应答 → **阻断**并提示，
  绝不停止、不干扰外来进程（可换 `--port` 安装）。

## Linux 的 linger（可选）

systemd 用户服务默认随登录会话运行，注销后停止。希望不登录也常驻的话执行：

```
loginctl enable-linger $USER
```

默认不开启：本地讲台随登录会话运行的语义更贴合使用场景。

## macOS 说明

macOS 已改用 DMG 安装（Conductor.app 菜单栏应用），本目录脚本不参与：

- DMG 已签名并公证：双击挂载、拖入应用程序、首次打开点一次常规确认即可；
  凭证缺失时构建回退临时签名，那类包才需要右键放行（构建日志会写明）；
- 安装、开机自启、凭证配置、卸载全部在菜单栏应用内完成，详见
  [stand/README.md](../stand/README.md)；
- 本目录的 `install.sh` / `uninstall.sh` 在 macOS 上运行会明确报错退出并提示
  使用 DMG。

## 平台实测状态

- Linux 的 shell 脚本按 POSIX 子集编写；macOS 上已实测脚本的 DMG 拒绝提示
  （install.sh / uninstall.sh 报错退出并指引 DMG），Linux 实机安装用例待实测
  （本仓库开发机为 macOS，已做语法检查与静态审查）；Windows 脚本要求
  PowerShell 5+（Windows 10+ 内置），Windows 用例待实测。
