# Conductor

一个串联多个 Agent 来编排 workflow（工作流）的项目。它把不同的 Agent 组织起来，在统一的编排下**合作**与**竞争**，最终完成用户交付的任务。

## 项目名称

**Conductor**（指挥家）—— 就像乐团指挥一样，它不亲自演奏每种乐器，而是协调所有 Agent，让它们按编排好的流程协同工作。

## 功能

- **任务编排**：把用户交付的任务拆解成 workflow（工作流），由多个 Agent 按流程执行。
- **多 Agent 协作**：不同的 Agent 各有所长，在编排下互相配合，共同推进任务。
- **合作与竞争**：支持多种协作模式 —— Agent 之间既可以合作完成同一目标，也可以竞争给出各自的方案，由编排层择优采用。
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
# 运行测试
uv run pytest
```

## License

内部项目，版权所有。
