# AGENTS.md — 开发规范

本文件是本项目的开发规范，所有开发者（含 AI Agent）在写代码之前必须先读完本文件，并严格遵守。

---

## 一、项目组织规范

### 1. 目录结构

```
conductor/
├── pyproject.toml        # uv workspace 根：定义 workspace 成员 + 根包的依赖、构建与工具配置（ruff / pytest）
├── README.md             # 项目说明
├── AGENTS.md             # 本文件：开发规范
├── .gitignore            # 版本库忽略规则
├── baton/                # baton 子项目：agent wrapper（独立打包子项目，详见 baton/README.md）
│   ├── pyproject.toml    # workspace 成员，只放项目元数据与依赖
│   ├── README.md
│   ├── docs/             # architecture / report-protocol-v1 / providers
│   ├── src/baton/        # baton 源码（src 布局）
│   └── tests/            # baton 测试（含 fake_agent / fixtures）
├── podium/               # podium 子项目：本地服务端（讲台），SQLite 存储，HTTP + WebSocket，按 turn spawn baton（独立打包子项目，详见 podium/README.md）
│   ├── pyproject.toml    # workspace 成员，只放项目元数据与依赖
│   ├── README.md
│   ├── docs/             # architecture / api（S6 定稿；api.md 为 podium API 权威源）
│   ├── src/podium/       # podium 源码（src 布局）
│   └── tests/            # podium 测试
├── musical/              # musical 子项目：Web 界面（单独目录、单独打包，详见 musical/README.md）
│   ├── pyproject.toml    # workspace 成员，只放项目元数据与依赖
│   ├── README.md
│   ├── frontend/         # 前端源码（React + Vite + TypeScript，npm 工程）
│   ├── src/conductor/musical/  # 构建产物目录（不入库，npm run build 生成；只有 __init__.py 入库），wheel 安装到 conductor/musical/
│   └── tests/            # musical 测试（产物布局校验）
├── stand/                # stand 子项目：macOS 菜单栏应用（谱架），Swift 工程，不参与 uv workspace，构建走自身脚本（详见 stand/README.md）
│   ├── Package.swift     # Swift Package 定义（最低 macOS 13，Stand/StandKit/StandTests 三个目标）
│   ├── README.md
│   ├── Sources/Stand/    # 应用入口与面板（SwiftUI）
│   ├── Sources/StandKit/ # 核心逻辑（环境解析、配置读写、进程托管）
│   ├── Tests/StandTests/ # 单元测试（swift test）
│   └── scripts/          # build-app.sh 等构建脚本
├── src/
│   └── conductor/        # 根包源码（src 布局，避免打包安装前的导入歧义）
│       ├── __init__.py
│       ├── __main__.py   # 程序入口（PyInstaller 打包指向这里）
│       ├── core/         # 编排核心：workflow 引擎、Agent 调度逻辑
│       ├── agents/       # 各类 Agent 的接入与实现
│       └── server/       # 服务端 / 底层逻辑（本地 server 已由 podium/ 子项目承担，此处留给编排层后续使用）
├── tests/                # 根包测试，目录结构与 src/conductor 保持对应
├── installer/            # 安装与卸载脚本（install.sh / uninstall.sh / install.ps1 / uninstall.ps1 / podium-start.ps1，随发布包分发）
├── web/  docs/           # 后续
└── .opencode/            # 本地工作区（临时文件、状态记录），禁止提交
```

构建组织为 **uv workspace**：根 `pyproject.toml` 定义成员（`members`），每个成员拥有各自的 `pyproject.toml` 并独立打包（baton / podium 各自打包为单一二进制）。成员的 `pyproject.toml` 只放项目元数据与依赖；ruff / pytest 等工具配置统一放在根 `pyproject.toml`，开发环境用根目录 `uv sync` 一次装全。

### 2. 基本要求

- **必须**使用 `pyproject.toml` 管理项目，禁止引入 `setup.py`、`setup.cfg`、`requirements.txt` 等重复的配置文件。
- 新增依赖一律通过 `uv add <包名>` 写入 `pyproject.toml`，禁止全局 `pip install` 后裸奔。
- 开发环境必须通过 `uv` 管理：`uv sync` 装依赖，`uv run` 执行命令。禁止直接使用 `python` 或 `python3`。
- 临时文件（调试日志、测试数据、中间产物等）只能写入 `$HOME/.agents/tmp/`，禁止写入 `/tmp` 或项目其他位置。每次运行必须使用独立子目录，避免并发任务互相影响。
- 每个功能模块必须有对应的测试，放在 `tests/` 下与源码目录对应的位置。
- **涉及 Web UI 的变更**：动手前必须先阅读 `designs/web/` 下的文档（`README.md`、`design-tokens.md`、`design-spec.md`、`navigation.md`、`components.md`）。页面结构或控件形态变化，先改 Penpot 画板并导出受影响的定稿图，再实现代码；旧图不适用时不得通过提高像素偏差阈值替代改稿。颜色、字体、圆角、常用间距必须使用 `design-tokens.md` 对应的 CSS 变量；仅设计图明确标出的尺寸或位置可使用数值，并在样式附近说明来源。所有滚动容器按 `design-spec.md` 使用统一滚动组件，禁止出现原生滚动条。

---

## 二、代码规范

### 1. Python 语言规范

- 遵循 PEP 8，统一用 `ruff format` 格式化、`ruff check` 做静态检查（配置见 `pyproject.toml`）。
- 所有函数、方法必须有类型注解（type hints），公共接口必须写 docstring。
- 命名规范：
  - 模块 / 包名：全小写下划线（`workflow_engine.py`）
  - 类名：大驼峰（`TaskOrchestrator`）
  - 函数 / 变量：小写下划线（`run_workflow`）
  - 常量：全大写下划线（`MAX_RETRY_COUNT`）
- import 顺序：标准库 → 第三方库 → 本项目，分组之间空一行（由 `ruff` 的 isort 规则自动保证）。
- 禁止提交调试代码（`print` 调试语句、注释掉的大段代码）。

### 2. 注释与文档

- 注释和文档用大白话，把"为什么这么写"讲清楚，禁止堆砌黑话和自造缩写。
- 对外暴露的接口（CLI 命令、API、公开函数）必须有使用示例。

### 3. Git 规范

- **严禁**在 `main` 分支上直接修改代码或提交。任何变更都必须在独立分支上走 MR 合入，包括 `ci/bump-tag.sh` 自动生成的发版提交。分支命名：
  - 新功能：`feat/<简短描述>`
  - Bug 修复：`fix/<简短描述>`
  - 文档更新：`doc/<简短描述>`
  - 发版分支（由 `ci/bump-tag.sh` 自动创建）：`chore/release-vX.Y.Z`
- 提交信息遵循 Conventional Commits：`feat: 新增 workflow 重试机制`，说清楚"改了什么"和"为什么改"。
- 每完成一个逻辑完整的模块就提交一次，保证随时可以回滚。
- 禁止提交：敏感信息（密钥、密码、Token、内网地址）、大型二进制文件、无关的调试日志。
- 代码变更如果影响 `docs/` 或 `README.md`，必须在同一个分支内同步更新文档并提交。

### 4. 校验规范

- **校验必须且只能在写入时做。** 一切校验（格式、语义、业务规则）只允许存在于数据的写入入口（创建 / 更新资源的接口），且只写一份。读取路径、使用路径（发布、发送、查询、调度）一律不得再实现任何校验逻辑，只消费已通过写入校验的数据。
- 使用路径中依赖运行环境才能确定的行为（例如步骤的 provider 能否确定）不是校验，是执行行为——由执行层按协议定义好的结果处理（成功、失败、错误码），任何一层不得以此为理由在执行前另做拦截。
- 模板声明和新收到的输出结果是不同资源：声明在模板写入时检查，新输出在接收为产物前检查；读取和调度不重复检查已保存声明。依赖本机 metadata 的 agent 可用性只返回 warning，实际失败由执行结果表达。
- 同一资源的校验逻辑只允许有一个实现，归属该资源的语义模块；校验接口（如 `POST /api/templates/validate`）与写入接口共享同一实现，不另写一份。
- 写入时无法判定合法性、依赖运行环境的项，以 warning 提示，不作为 error 拒绝。
- 使用路径对已写入数据只做「引用存在性」处理（如模板不存在 → 404），不做规则校验。

### 5. 语言与文案规范

- Code identifiers, comments, docstrings, and repository-owned file names must use English. System-generated text must use English. Preserve user input, agent output, and externally defined data verbatim; document narrowly scoped exceptions. Markdown prose may use Chinese; file names and project code examples follow the English rule.

- **非用户输入与 agent 产出的内容一律英文。** 错误文案、日志、CLI 输出、内置提示词模板、帮助文本等系统生成文本全部用英文；用户输入与 agent 输出内容按原样保留，不做翻译。守卫测试 `podium/tests/test_runtime_language.py` 以 AST 扫描 podium / baton / conductor 运行时源码的字符串字面量，出现中日韩字符即测试失败；如确需中文数据字面量，先在守卫中登记白名单并写明理由。
- 文案禁用自造词与黑话（如「机制失败收场」「词表」「无人值守组合」），用直白英文短句表达。
- 错误文案结构 = 发生了什么（+ 怎么改）：先陈述事实，能给行动指引就给（如「clear the step's agent field or use a provider that supports agents」）；实现层的原理说明放注释或日志，不进用户可见文案。

---

## 三、验证要求

提交前必须根据变更类型执行对应的验证，**不是所有变更都要走全套流程**，按下面四条对号入座：

1. **涉及服务端 / 底层逻辑的功能开发**：必须执行打包，并完成本地安装验证（安装后实际运行确认功能正常）。
2. **当前任务由运行中的服务托管**：只执行打包即可，本地安装这一步交给用户来执行，不要替用户安装。
3. **只涉及 musical 前端的变更**：执行 `npm run lint` / `npm run test` / `npm run check` / `npm run build` 确认构建通过（产物生成到 `musical/src/conductor/musical/`，不入库、不提交），无需做全功能打包。页面类里程碑必须先更新 Penpot 定稿图，再运行 `npm run visual` 像素对比；偏差清单只用于已确认的渲染差异，不得代替缺失的定稿图（见 musical/README「视觉对比」一节）。最终验证必须实际打开页面做浏览器视觉走查。
4. **涉及前端的最终功能验证**：必须做视觉验证（实际打开页面确认显示和交互正常），不能只靠代码检查和单元测试。
5. **stand（macOS 菜单栏应用）变更**：`cd stand && swift test` 通过；涉及 `.app` 组装 / DMG 打包时实际执行 `stand/scripts/build-app.sh` 确认产物正常；界面与进程行为按 stand/README「遗留项」清单人工走查。

musical 前端构建需要 **Node.js ≥ 20.19**（Vite 7 的最低版本要求）；仅开发前端、生成产物时需要——构建产物不入版本库，`uv sync` 与 PyInstaller 打包不需要 Node，但 wheel 打包与安装包组装（make-release.sh / build-app.sh）前必须先 `npm run build` 生成产物。

通用要求：

- 提交前所有能跑的本地测试（`uv run pytest`）必须全部通过。
- 能跑静态检查就跑：`uv run ruff check .`、`uv run ruff format --check .`。
- 安装脚本变更需在对应平台实际执行安装与卸载验证，不能只做语法检查。
- 推送后关注流水线（Pipeline）结果，红了必须处理完才能算任务完成。

---

## 四、合规要求

1. **安全红线**：严禁在代码、配置、文档中硬编码任何密钥、密码、Token、内网 IP、Base64 凭证。所有敏感数据必须通过环境变量或 Secret 注入。
2. **数据脱敏**：任何输出（日志、文档、对话）不得暴露内部网络拓扑或未脱敏的业务数据。
3. **临时文件**：所有临时文件只能写在 `$HOME/.agents/tmp/` 的独立子目录中，禁止任何临时文件进入版本库。
4. **授权边界**：只做任务范围内的事。不主动扩大改动范围、不修改任务未指定的文件、不顺手"优化"无关代码。发现任务范围外的问题，先反馈，不擅自处理。
5. **依赖合规**：引入第三方依赖前确认其开源协议与项目场景兼容，优先选择维护活跃的主流库。
