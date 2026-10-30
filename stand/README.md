# stand（谱架）

conductor 的 macOS 菜单栏应用，对外名称 **Conductor（Conductor.app）**。常驻菜单栏，负责托管 podium 子进程（开机自启、环境解析、崩溃重启）、提供 Web 控制台入口与统计 / 实时状态查看。

设计文档：`.opencode/plans/req-macos-menubar-stand-design.md`

## 与其他子项目的关系

- 独立 Swift Package，**不参与 uv workspace**，构建走自身的 `scripts/build-app.sh`；
- 通过 podium 现有 HTTP API 交互，podium / baton 源码零改动；
- 本目录只放源码与构建脚本，打包产物（.app / DMG）输出到 `dist/`（已被 `.gitignore` 忽略）。

## 构建

前置：macOS 13+，Xcode 15+ 命令行工具（`xcode-select --install`）；podium / baton 的 PyInstaller 产物（构建方法见 `installer/make-release.sh` 头部说明）。

```bash
stand/scripts/build-app.sh                              # 内嵌仓库 dist/podium、dist/baton
stand/scripts/build-app.sh --podium-dir <dir> --baton-dir <dir>
```

产出 `stand/dist/Conductor.app`，双击即可运行。无 Apple 开发者账号，构建脚本对 .app 做临时签名；从网上下载的构建产物首次打开需「右键 → 打开」放行一次。

测试（纯逻辑单元测试，不依赖界面）：

```bash
cd stand && swift test
```

## 工作原理（当前已实现）

- 应用启动后按 `stand.json` 配置（`~/.conductor/podium/stand.json`，首次启动自动生成，权限 0600）托管 podium 子进程；
- **登录环境解析**：每次启动 podium 前执行一次登录 shell（`$SHELL -il -c printenv`，5 秒超时）拿到用户终端的完整环境（PATH、API Key 等）注入子进程。用户新装 agent 命令行程序后，重启 podium 即生效；
- **端口身份判定**：启动前探测 `/api/health`——已有 podium 在跑则进入只观察模式（不重复启动、不做托管操作）；端口被外来进程占用则进入错误状态，绝不去动那个进程；
- **崩溃自动重启**：子进程意外退出按 1 → 2 → 5 → 10 秒间隔逐次加长重启，稳定运行满 60 秒计数清零；运行中每 5 秒健康轮询，连续 3 次失败判定卡死并按崩溃处理；
- **退出清理链**：面板「退出」、Cmd+Q、直接对应用发 `kill -TERM` / `kill -INT` 都走同一条链——先向 podium 发 SIGTERM（最多等 10 秒，仍在则 SIGKILL），再退出应用，不留孤儿进程；
- 开发调试可用 `STAND_PODIUM_EXEC` / `STAND_BATON_EXEC` 环境变量覆盖内嵌产物路径。

## 当前进度

- [x] P1 工程初始结构：Swift Package 骨架、MenuBarExtra（window 样式）面板、三态状态模型、`build-app.sh` 组装可运行的 .app
- [x] P2 子进程托管：ShellEnv 登录环境解析、SettingsStore（stand.json 读写）、Supervisor（启动 / 停止 / 崩溃重启 / 健康轮询 / 端口身份判定 / 只观察模式）、信号清理链、.app 内嵌 podium + baton、面板托管操作与控制台打开

## 已知限制（当前阶段）

- 面板统计摘要与在途任务仍是占位（P3 接入 `/api/stats` 与 `/api/sessions`）；系统通知未接入（P3）；
- 设置窗口与开机自启开关未接入（P4）；单实例锁未接入（P4）；
- DMG 发布、make-release.sh 接入、install.sh 移除 Darwin 支持（P5）；
- 应用图标暂为系统默认空白图标（.app 未带图标资源，菜单栏图标为 SF Symbol 占位）；
- 测试与面板 Preview 的中间产物使用系统临时目录（`FileManager.default.temporaryDirectory` / `/tmp` 前缀路径），属规范豁免场景：由系统自动清理、不落项目目录；运行期与构建产物仍严格遵守临时文件只写 `.opencode/tmp/` 的要求；
- 登录环境解析不支持多行取值的环境变量（printenv 输出里没 = 号的行直接丢弃）；
- shell 配置文件里的调试输出（例如遗留的 echo）会被当成环境变量注入给 podium，请保持 shell 配置文件无杂散输出；
- 临时签名不含 App Sandbox（有意不启用：沙盒会被子进程继承，agent 将无法读写用户项目目录；详见设计文档 §4.3）。
