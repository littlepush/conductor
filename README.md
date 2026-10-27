# Conductor

一个串联多个 Agent 来编排 workflow（工作流）的项目。它把不同的 Agent 组织起来，在统一的编排下**合作**与**竞争**，最终完成用户交付的任务。

## 项目名称

**Conductor**（指挥家）—— 就像乐团指挥一样，它不亲自演奏每种乐器，而是协调所有 Agent，让它们按编排好的流程协同工作。

## 整体架构

Conductor 生态由四部分组成：

| 组成 | 说明 | 代码位置 |
| --- | --- | --- |
| **podium** | 本地 server（讲台）：SQLite 存储，对外提供 HTTP + WebSocket，按 turn spawn baton | [`podium/`](podium/README.md) |
| **baton** | agent wrapper：对接各种 agent（优先 ACP 协议），把有差异的输入输出归一化后上报给 server | [`baton/`](baton/README.md) |
| **musical** | Web 界面：React + Vite 构建，产物随 musical 包安装到 conductor/musical，由 podium 经 /web 前缀托管（打开 / 自动跳转 /web/），开发期支持跨域（--cors-origin） | [`musical/`](musical/README.md) |
| 移动端 app | 手机端界面 | 范围外，另行立项 |

仓库按 **uv workspace** 组织：根 [pyproject.toml](pyproject.toml) 定义 workspace 成员，各成员（`baton/`、`podium/`、`musical/`）拥有各自的 `pyproject.toml`，独立打包。baton 与 podium 各自以 PyInstaller 打包为单一二进制（`baton.spec` / `podium.spec` → `dist/`）；musical 以 hatchling 打包为 Python 包（静态产物安装到 `conductor/musical/`，podium 经 sys.path 探测发现）。podium 的 API 与架构文档见 [podium/docs/](podium/docs/)（api.md 为 API 权威源）。

## 功能

- **编排工作流（已交付）**：用声明式模板把一个用户输入编排成多 Agent 工作流——
  每个步骤目标为 (provider, agent)，podium 按模板依次调度；上下文经固定的四段式
  拼接在步骤间传递（用户输入 + 上一步骤输出 + 额外补充的信息 + 步骤指令）。
  支持：输出契约驱动的条件分流与返工循环（循环预算防死循环）、产物（artifact）
  跨步骤传递与交付登记、final_response 终态回复、步骤级与 turn 级超时、取消传播、
  全流程可观测（jobs / 产物 / 转移审计可查询）。模板经
  [podium 的 /api/templates](podium/docs/api.md) 管理，DSL 规范见
  [podium/docs/templates.md](podium/docs/templates.md)。
- **多 Agent 协作**：不同的 Agent 各有所长，在编排下互相配合，共同推进任务。
- **合作与竞争**：合作模式已由编排模板承载；分流与汇聚（竞争模式）已交付，并行执行已交付（步骤 `mode: "parallel"` + 模板 `max_parallel` + `join: "any"`，设计见 `.opencode/plans/req-orchestration-fork-join-parallel-design.md` §4.3）
- **统一交付**：无论中间经过多少个 Agent，最终向用户交付一个完整的任务结果。

## 技术栈

- 开发语言：Python
- 项目管理：[pyproject.toml](pyproject.toml)（统一管理依赖、构建与工具配置）
- 交付形态：**纯二进制可执行文件**（使用 [PyInstaller](https://pyinstaller.org/) 打包，无需安装 Python 环境即可运行）

## 安装

### 方式一：下载二进制（推荐）

从项目的发布页面（Releases）下载对应平台的二进制文件，放到 `PATH` 目录下即可：

```bash
# 以 macOS / Linux 为例
mv conductor /usr/local/bin/
chmod +x /usr/local/bin/conductor
```

### 方式二：从源码构建

需要本机已安装 Python 3.11+ 和 [uv](https://docs.astral.sh/uv/)：

```bash
# 1. 克隆仓库
git clone git@code.impush.cc:pushlab/conductor.git
cd conductor

# 2. 安装依赖（含开发依赖）
uv sync

# 3. 打包成二进制
uv run pyinstaller --onefile --name conductor src/conductor/__main__.py

# 打包产物在 dist/ 目录下
./dist/conductor --help
```

## 使用方式

```bash
# 查看帮助
conductor --help

# 提交一个任务，由 Conductor 编排多个 Agent 完成
conductor run "你的任务描述"
```

> 项目处于初始化阶段，具体命令行参数以后续版本为准。

## 开发

开发前请务必阅读 [AGENTS.md](AGENTS.md)，其中包含了项目组织规范、代码规范、验证要求和合规要求。

```bash
# 安装依赖（uv workspace：根包与全部成员装进同一个虚拟环境）
uv sync

# 运行全部测试（含 baton 与 podium）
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
