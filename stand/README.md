# stand（谱架）

conductor 的 macOS 菜单栏应用，对外名称 **Conductor（Conductor.app）**。常驻菜单栏，负责托管 podium 子进程（开机自启、环境解析、崩溃重启）、提供 Web 控制台入口与统计 / 实时状态查看。

设计文档：`.opencode/plans/req-macos-menubar-stand-design.md`

## 与其他子项目的关系

- 独立 Swift Package，**不参与 uv workspace**，构建走自身的 `scripts/build-app.sh`；
- 通过 podium 现有 HTTP API 交互，podium / baton 源码零改动；
- 本目录只放源码与构建脚本，打包产物（.app / DMG）输出到 `dist/`（已被 `.gitignore` 忽略）。

## 构建

前置：macOS 13+，Xcode 15+ 命令行工具（`xcode-select --install`）。

```bash
stand/scripts/build-app.sh
```

产出 `stand/dist/Conductor.app`，双击即可运行。无 Apple 开发者账号，构建脚本对 .app 做临时签名；从网上下载的构建产物首次打开需「右键 → 打开」放行一次。

## 当前进度（P1：工程初始结构）

- [x] Swift Package 骨架（`Package.swift`，最低 macOS 13）
- [x] MenuBarExtra（window 样式）面板，静态布局：状态行、打开 Web 控制台（占位置灰）、统计摘要（占位）、在途任务（占位）、退出
- [x] 三态状态模型 `StandStatus`（已停止 / 运行中 / 等待人工输入），菜单栏图标与面板状态行共用
- [x] `build-app.sh` 组装可运行的 .app（临时签名，暂不内嵌 podium / baton，不产出 DMG）

## 已知限制（当前阶段）

- 面板全部为静态内容，无 podium 托管逻辑（P2）、无统计数据与通知（P3）、无设置窗口与开机自启（P4）、无 DMG 发布（P5）；
- 菜单栏图标用 SF Symbol 占位（`circle` / `circle.fill` / `exclamationmark.circle.fill`），正式图标资源在后续阶段替换。
