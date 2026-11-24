# Conductor

一个串联多个 Agent 来编排 workflow（工作流）的项目。它把不同的 Agent 组织起来，在统一的编排下**合作**与**竞争**，最终完成用户交付的任务。

## 项目名称

**Conductor**（指挥家）—— 就像乐团指挥一样，它不亲自演奏每种乐器，而是协调所有 Agent，让它们按编排好的流程协同工作。

## 整体架构

Conductor 生态由六部分组成：

| 组成 | 说明 | 代码位置 |
| --- | --- | --- |
| **podium** | 本地 server（讲台）：SQLite 存储，对外提供 HTTP + WebSocket，按 turn spawn baton | [`podium/`](podium/README.md) |
| **baton** | agent wrapper：对接各种 agent（优先 ACP 协议），把有差异的输入输出归一化后上报给 server | [`baton/`](baton/README.md) |
| **musical** | Web 界面：React + Vite 构建，产物随 musical 包安装到 conductor/musical，由 podium 经 /web 前缀托管（打开 / 自动跳转 /web/），开发期支持跨域（--cors-origin）。支持桌面与移动端 Web 页面、八套内置皮肤及自定义皮肤；密度为固定值。当前设计与尚未同步的图稿见 [designs/web](designs/web/README.md) | [`musical/`](musical/README.md) |
| **stand** | macOS 菜单栏应用（谱架）：常驻菜单栏托管 podium（开机自启、登录环境解析、崩溃重启），一键打开 Web 控制台，查看统计与在途任务；macOS 发布形态为 DMG（Conductor.app，拖入应用程序即装） | [`stand/`](stand/README.md) |
| **c_major** | 原生 iPhone / iPad 客户端：一个 Universal iOS 工程（单 Xcode 工程、单应用 target，无独立库）。第一版手动填写 podium 地址与认证信息直连（无认证 / API Token / Basic），已按 2026-11 Glass 定稿批次完成重写，覆盖会话、实时消息、输入、人工请求、队列、文件、附件、图片、应用内网页与终端；conductor 账号接入（work item 288）：登录 conductor 账号后从服务列表添加远程服务（API 与 WebSocket 走 `/p/{service_id}` 前缀，账号令牌存钥匙串）。真机整体验收尚未执行。重写状态、页面对应与验证入口见 [`c_major/c_major_ios/README.md`](c_major/c_major_ios/README.md) | [`c_major/`](c_major/c_major_ios/README.md) |
| **conductor service** | 总代理服务：提供用户账号（注册/登录、网站会话）、iOS 账号令牌、podium 设备授权与个人服务登记；自带网站页面（首页 / 登录 / 注册 / 服务列表 / 设备授权确认），并通过出站隧道 `WS /connect/v1` 接收 podium 连接，把网站会话或 iOS 令牌认证过的请求代理到对应 podium（musical 页面与 API/WebSocket 走 `/p/{service_id}` 前缀）。协议权威源见 [`conductor/docs/api.md`](conductor/docs/api.md) | [`conductor/`](conductor/README.md) |

仓库按 **uv workspace** 组织：根 [pyproject.toml](pyproject.toml) 定义 workspace 成员，各成员（`baton/`、`podium/`、`musical/`、`conductor/`）拥有各自的 `pyproject.toml`，独立打包（stand 是 Swift 工程，不参与 uv workspace，构建走 `stand/scripts/build-app.sh`；c_major 是 Xcode 工程，同样不参与 uv workspace）。baton 与 podium 各自以 PyInstaller 打包为 onedir 目录（可执行文件与运行依赖一起分发）（`baton.spec` / `podium.spec` → `dist/`）；musical 以 hatchling 打包为 Python 包（静态产物安装到 `conductor/musical/`，podium 经 sys.path 探测发现）；conductor service 是 hatchling Python 包（`conductor-service` 命令行入口）。podium 的 API 与架构文档见 [podium/docs/](podium/docs/)（api.md 为 API 权威源），conductor service 的协议文档见 [conductor/docs/api.md](conductor/docs/api.md)。

## 功能

- **编排工作流（已交付）**：用声明式模板把一个用户输入编排成多 Agent 工作流——
  每个步骤目标为 (provider, agent)，podium 按模板依次调度；上下文经固定的三段式
  拼接在步骤间传递（用户输入 + 输入信息 + 步骤指令），步骤间数据全部走命名产物
  （每个步骤完成时自动写内置条目 <step_id>.step_response，条目可声明按批消费
  consume=once）。支持：判断条目驱动的条件分流与返工循环（路由单表 + 条件合取，
  循环预算防死循环）、产物（artifact）跨步骤传递、final_response 终态回复、
  步骤级与 turn 级超时、取消传播、全流程可观测（jobs / 产物 / 转移审计可查询）。
  模板经 [podium 的 /api/templates](podium/docs/api.md) 管理，DSL 规范见
  [podium/docs/templates.md](podium/docs/templates.md)。
- **多 Agent 协作**：不同的 Agent 各有所长，在编排下互相配合，共同推进任务。
- **合作与竞争**：合作模式已由编排模板承载；分流与汇聚（竞争模式）已交付，并行执行已交付（步骤 `mode: "parallel"` + 模板 `max_parallel` + `join: "any"`，规则见 [模板协议](podium/docs/templates.md) 的分流与汇聚章节）
- **统一交付**：无论中间经过多少个 Agent，最终向用户交付一个完整的任务结果。
- **扩展配置统一管理（已交付）**：MCP 服务器（支持「公共值 + 按 provider 覆盖」的通用
  差异化机制）、AGENTS.md（全局段 + 各 provider 差异段）、skills 技能包
  （zip 上传或在线创建）统一存 podium，编辑后自动经 `baton sync` 写入各 provider 的原生配置
  文件（写入前自动备份 `.conductor-bak`，非托管内容一律不动）；musical 设置中心新增
  EXTENSIONS 页（同步状态 / AGENTS.md 编辑 / MCP 服务器 / Skills 四区，界面全英文）。
  详见 [podium/docs/api.md §17–§19](podium/docs/api.md) 与
  [baton/docs/provisioning.md](baton/docs/provisioning.md)。

## 技术栈

- 开发语言：Python
- 项目管理：[pyproject.toml](pyproject.toml)（统一管理依赖、构建与工具配置）
- 交付形态：**纯二进制可执行文件**（使用 [PyInstaller](https://pyinstaller.org/) 打包，无需安装 Python 环境即可运行）

## 安装

### macOS：下载 DMG 安装（推荐）

从项目的发布页面（Releases）下载对应架构的 DMG
（`Conductor-<版本>-macos-<架构>.dmg`，Apple Silicon 选 arm64，Intel 选 x86_64）：

1. 双击挂载 DMG，把 **Conductor.app 拖进「应用程序」文件夹**（卷内有替身，拖一下即完成安装）；
2. 首次打开弹一次常规的「已从互联网下载」确认框，点「打开」即可（安装包已签名
   并公证，无需右键放行）；
3. 菜单栏出现 Conductor 图标，podium 由应用自动托管启动；需要开机自启在面板里打开
   「开机自启」开关（「系统设置 → 通用 → 登录项」里也能管理）。

菜单栏应用托管 podium：登录环境每次启动重新解析（新装 agent 命令行程序后重启
podium 即生效）、崩溃自动重启、退出即优雅关停，不再需要 LaunchAgent / launchctl。
功能与使用详见 [stand/README.md](stand/README.md)。

### Linux / Windows：下载发布包安装

从项目的发布页面（Releases）下载对应平台的发布包
（`conductor-<版本>-<平台>-<架构>.tar.gz`，Windows 为 `.zip`），解压后执行
安装脚本。发布包内是三个独立产物：`podium/`（服务端）、`baton/`
（agent 封装）、`musical/`（Web 界面），安装脚本把它们装到各自位置：

```bash
# Linux
tar -xzf conductor-<版本>-<平台>-<架构>.tar.gz
cd conductor-<版本>-<平台>-<架构>
./install.sh
```

Windows 解压 zip 后，在 PowerShell 里执行 `.\install.ps1`。

安装脚本会自动完成：把 podium 与 baton 部署到 `~/.local/bin`、把发布包内
独立的 musical 目录（Web 界面产物）复制到数据目录的 `share/web`、初始化数据
目录（默认 `~/.conductor/podium`）、注册并启动用户级系统服务（全程不需要
管理员权限）。装完打开
http://127.0.0.1:4099/web/ 即可使用。鉴权账号、端口等安装参数与平台服务
细节见 [installer/README.md](installer/README.md)。

### 手动放置二进制（进阶用法，Linux / Windows）

发布包内的 podium 与 baton 是 PyInstaller onedir 应用目录（目录内含可执行文件
与全部依赖），也可以不用安装脚本，手动放进本机自行管理：

```bash
mv podium baton ~/.local/lib/conductor/
ln -s ~/.local/lib/conductor/podium/podium ~/.local/bin/podium
ln -s ~/.local/lib/conductor/baton/baton ~/.local/bin/baton
```

手动放置时不初始化数据目录、不配置系统服务：开机自启与崩溃自动重启只有
安装脚本配置的服务才有。podium 的 PyInstaller 二进制不内嵌 Web 界面：
把发布包的 `musical/` 目录（或任意 musical 构建产物）放到
`<数据目录>/share/web` 即能被自动发现，见
[podium/docs/api.md](podium/docs/api.md) §12。

### 从源码构建

需要本机已安装 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)：

```bash
# 1. 克隆仓库
git clone git@code.impush.cc:pushlab/conductor.git
cd conductor

# 2. 安装依赖（含开发依赖）
uv sync

# 3. 打包成二进制
uv run pyinstaller baton.spec
uv run pyinstaller podium.spec

# 打包产物在 dist/ 目录下（onedir 目录形态，可执行文件在目录内部）
./dist/podium/podium --help
```

发布包由 `installer/make-release.sh` 从构建产物组装，见
[installer/README.md](installer/README.md)。

## 发布与版本

- **版本规则**：发布版本以 git tag（`vX.Y.Z`）为准，详见 [VERSION.md](VERSION.md)；
- **流水线**：合并请求的流水线自动跑三个检查 job（Python 测试与静态检查、musical 前端
  检查、stand 的 Swift 测试），只做构建与测试通过性检查，不打包；检查只在合并请求
  流水线做，main 分支不创建流水线（代码经 MR 检查通过后才合入）；
  所有流水线里的 job 全部自动执行，没有需要人工点击的节点；
- **发版入口**：在本地 main 分支运行 `./ci/bump-tag.sh`（可带版本号参数，如
  `./ci/bump-tag.sh 0.2.0`；自动推导时可用 `--major` / `--minor` / `--patch`
  （默认 patch）指定升哪一位；加 `--dry-run` 只做检查与推导、不真正建 tag），
  它按 VERSION.md 的推导顺序算出下一个版本，从 main 拉发版分支生成发版提交、
  经 MR 合入 main（发版分支不触发检查流水线，合入 main 也不触发流水线），
  再用 glab 在合入提交上创建 tag，然后持续打印 tag 流水线的链接与状态；
  tag 流水线自动打包 mac（DMG）与 linux（tar.gz）两平台安装包，随后自动创建
  GitLab Release 并把安装包挂为附件；
- **构建镜像重建**：`ci/Dockerfile.linux-builder` 或依赖、工具变更合入 main 后，
  用触发令牌命令重建一次 `registry.impush.cc/pushlab/conductor/builder:1`（构建
  复用 registry 上的旧镜像做缓存，内容不变时秒级完成），细节见该文件头注释；
- **下载安装包**：一律从项目的 Releases 页下载，长期保存；流水线里的 artifacts 只是
  传递安装包的中间产物，7 天自动过期，不作为下载入口。

## 使用方式

**macOS**：Conductor 常驻菜单栏（安装 DMG 后）。点开菜单栏图标即可：打开 Web 控制台
（一键直达 http://127.0.0.1:4099/web/）、查看运行状态与统计摘要、查看在途任务并点击
直达会话页、停止 / 启动 / 重启 podium、打开「开机自启」开关、打开设置窗口改监听地址与凭证。
任务进入「等待人工输入」时会发系统通知，点击直达对应会话。

**Linux**：podium 作为用户级系统服务运行，登录后自动启动；打开
http://127.0.0.1:4099/web/ 进入 Web 界面（浏览器访问 `/` 会自动跳转到
`/web/`）。

**Windows**：podium 由登录时触发的计划任务拉起，同样打开
http://127.0.0.1:4099/web/ 使用。

服务管理命令（服务名：Linux `podium.service`、Windows 计划任务
`ConductorPodium`；macOS 的服务管理就是上面的菜单栏面板）：

```bash
# Linux（systemd 用户单元）
systemctl --user status podium
systemctl --user stop podium
systemctl --user start podium

# Windows（计划任务）
schtasks /Query /TN ConductorPodium
schtasks /End /TN ConductorPodium
schtasks /Run /TN ConductorPodium
```

升级：macOS 拖入新版本的 Conductor.app 即可（数据目录不动）；Linux / Windows
解压新发布包后重新执行安装脚本（数据目录不动，旧版本二进制保留为 `.old` 可回退）。
卸载：macOS 菜单栏退出后删除 Conductor.app（数据目录按需自行删除）；Linux 执行
`uninstall.sh`、Windows 执行 `uninstall.ps1`，默认保留数据目录，`--purge` 才删除数据。

手动放置二进制、不带安装脚本的用法：

```bash
# 启动本地服务（数据目录自动初始化）
podium serve

# 查看帮助
podium --help
```

## 远程访问（可选，默认关闭）

远程访问由 conductor 总代理服务承载：一个 conductor 实例持有用户账号，
podium 自愿接入后，同一账号可以在外网通过 conductor 网站 / iOS 客户端使用
自己的 podium。**不注册账号、不开启远程连接时，podium 行为与纯本地模式
完全一致**——本地 API、musical 界面（`/web/`）、stand 菜单都不需要账号。

使用路径：

1. **podium 侧登录**：在 stand 菜单点 `Sign in…`（无 stand 的平台用
   `podium account login`），podium 显示 8 位确认码并打开 conductor 的
   授权确认页；在已登录 conductor 账号的浏览器里确认后，podium 自动取得
   设备授权并按服务登记（一台 podium 对应个人列表里的一个服务）。
2. **启用远程连接**：登录成功不会自动启用。macOS 在 stand 设置窗口的
   「Conductor Remote Access」区块打开开关并填 conductor 地址；命令行用
   `PUT /api/conductor/remote`（见 [podium/docs/api.md §22](podium/docs/api.md)）。
   启用后 podium 主动向 conductor 发起出站连接，本机不开任何新入站端口。
3. **远程使用**：登录同一账号后，conductor 网站 `/services` 列出自己的
   服务，「Open Web」以 `/p/{service_id}/web/` 前缀打开同一份 musical 界面；
   iOS 客户端登录 conductor 账号后从服务列表添加远程服务（API 与 WebSocket
   走 `/p/{service_id}` 前缀，令牌存钥匙串）。其他账号的服务不可见，
   内部执行接口不经代理开放。

账号状态、登录 / 退出与协议细节：
conductor 侧见 [conductor/docs/api.md](conductor/docs/api.md)，podium 本机
管理接口见 [podium/docs/api.md §22](podium/docs/api.md)，连接器行为见
[podium/docs/architecture.md §11](podium/docs/architecture.md)。

## 开发

开发前请务必阅读 [AGENTS.md](AGENTS.md)，其中包含了项目组织规范、代码规范、验证要求和合规要求。

```bash
# 安装依赖（uv workspace：根包与全部成员装进同一个虚拟环境）
uv sync

# 根据相对 main 的改动运行相关 Python 测试（含未提交和未跟踪文件）
uv run python ci/run_python_tests.py

# 明确需要完整检查时运行全部 Python 测试
uv run pytest

# baton 命令
uv run baton --help

# podium 命令
uv run podium --help

# musical 前端（需要 Node.js ≥ 20.19；构建产物随源码一起提交）
cd musical/frontend
npm ci            # 安装依赖（package-lock.json 锁定，可复现）
npm run dev       # 开发服务器（/api、/ws 代理到 127.0.0.1:4099，界面 http://localhost:5173/web/）
npm run build     # 重建产物到 musical/src/conductor/musical/
```

## License

内部项目，版权所有。
