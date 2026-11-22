# baton

baton 是 conductor 的 **agent wrapper**：对接各种 agent（每个 agent 即一种 **provider**，优先走 ACP 协议），把有差异的输入输出**归一化**成统一事件流后上报给本地 server。

## 定位

- baton 是 **server 的内部子进程**：用户只接触 server / web ui / 移动端，永远不直接使用 baton。它没有用户界面，也不对最终用户负责，一切从简。
- **每个 turn 一个独立进程**：server 为每个 turn spawn 一个 baton 进程，必传启动参数只有 `chat_session_id + provider`，进程完成该 turn 后退出，不存在常驻进程。
- agent 必须在当前 turn 内等待自己启动的子 agent、后台命令和其他异步工作，并处理结果后再结束；baton 退出后不会继续监控或自动恢复这些工作。podium 会在下发 prompt 时附加英文执行规则，详见 `podium/docs/api.md` §10.5。
- **baton 不存储任何内容**：正式模式（run）不落任何本地状态。跨 turn 的上下文延续靠 server 侧持久化的 **binding**（`chat_session_id + provider → provider_session_id`）与 agent 自身的会话持久化。

## 安装

baton 是仓库 uv workspace 的成员，开发环境下随仓库一起安装：

```bash
# 在仓库根目录执行
uv sync

# 确认可用
uv run baton --help
```

正式发布使用仓库根目录的 `baton.spec` 构建 PyInstaller onedir 目录；可执行文件与依赖必须一起分发。Linux 发布包由 [installer](../installer/README.md) 组装，macOS 发布包由 [stand](../stand/README.md) 组装为包含 baton 与 podium 的 DMG。

## 命令

六个命令均已实现：run / probe / providers / doctor / metadata / sync。

### run（正式入口）

```bash
baton run --provider opencode --session cs_7f3e --workdir /path/to/project [--server-url URL] [--agent ID] [--thought-level VALUE] [--model ID]
```

- 由 **server 按 turn spawn** 的内部子进程，用户不直接使用；server 把启动参数、收到的命令、baton 上报的事件与 turn 一一关联。
- 启动参数（argv）只传 id 类短字段，**不传 prompt 内容**：
  - `--provider`：内置 catalog 条目名；
  - `--session`：chat session id；
  - `--workdir`：必传，agent 会话的工作目录（server spawn 的进程 cwd 是安装目录，必须显式传入）；
  - `--server-url`：server 地址，也可经环境变量 `BATON_SERVER_URL` 注入；
  - `--agent`（可选）：切换到该 agent——合法取值 = metadata 的 agents 清单中
    **mode 型（primary）条目的 id**（含 `default` 标记者即 provider 默认）；
    省略 = 不做任何 mode 切换；未知 id → 启动自检失败（退出码 2）；
  - `--thought-level`（可选）：设置推理力度档位——合法取值 = metadata 的
    `thought_levels` 值域；省略 = 不调整；无法生效时上报
    `thought_level_apply_failed` error 事件（含可用值域）后降级继续，不阻断 turn；
  - `--model`（可选，Issue #21）：指定模型——合法取值 = metadata 的 `models`
    清单条目的 id（`provider_id/model_id` 形态）；省略 = provider 自身缺省行为
    （ACP 通道用 agent 配置里的当前模型，zcode 通道走默认模型绑定梯子）；
    无法生效时上报 `model_apply_failed` error 事件后降级继续，不阻断 turn；
  - `--decline-mode-switch`（可选，默认 `true`）：自动拒绝模式切换审批
    请求——agent 调用 ExitPlanMode（plan 模式切到执行模式前的计划审批）时
    发出的反向请求，baton 直接按该 provider 的拒绝形态应答，不挂起、不上报
    人工请求，agent 收到拒绝后按自己的路径继续（与无人值守的自动化执行
    不符，默认对所有会话关闭该审批交互；详见协议文档 §7.1.1 的例外说明）。
    ExitPlanMode 的工具帧也整体不上报（Issue #237：被拒的调用永远不会再有
    终态帧，报出去就是一行永远 pending 的调用；按调用 id 抑制全部帧，
    `turn_finished.open_tool_calls` 不收录，且与开关无关）。
    传 `--decline-mode-switch=false` 恢复人工审批（现状行为）。**zcode 与
    ACP（kimi / opencode 等）生效**，其余 provider（cursor 无人工请求能力，
    codex / exec 未实测到该请求）传入无效果（工具帧抑制在归一层实现，
    对全部 provider 的工具帧生效）。
  - `--new-session`（可选，默认 `false`，Issue #289）：忽略已存 binding，
    按 miss 新建 native 会话（codex 即 thread/start），新会话 id 经既有写回
    路径覆盖旧 binding。供 podium 在启动失败（任务从未执行）后的一次备用
    尝试使用；缺省 false，普通运行仍恢复已存会话。
- prompt 内容经协议交互下发：baton 上报 `session_started` 事件后，server 组织最终 prompt，经 WebSocket 命令下发本 turn 的 prompt（决策 11）。

### probe（调试入口）

```bash
baton probe --provider opencode --session cs_t1 --workdir . --prompt "文本" [--fresh] [--agent ID] [--thought-level VALUE] [--model ID]
```

不连 server 的本地调试模式：输出全部打到 console，便于肉眼验证归一化结果。session 连续性靠本地 debug 缓存（`~/.conductor/baton/debug/`），`--fresh` 忽略并清除该 session 的缓存后全新开始。`--prompt` 是「argv 不传内容」规则的唯一调试例外。`--agent` 属补缺（当初评审决策 11 只给 run 实现，probe 遗漏）；`--thought-level` / `--model` 与 run 同义同错（无法生效时打降级 error 行，不阻断）；`--decline-mode-switch` 与 run 同义同缺省（模式切换审批自动拒绝，默认开启）。

### providers

```bash
baton providers list
```

内部排障：查看内置 catalog 与本机安装状态。内置条目目前为 opencode / zcode / kimi / cursor / codex 五个；kimi 的二进制官方安装在 `~/.kimi-code/bin/kimi`，未加入 PATH 时用本地覆盖 command 指向该绝对路径。

### doctor

```bash
baton doctor
```

内部排障：自检 server 可达性 / 安装状态 / 日志目录可写性。

### metadata（能力探测）

```bash
baton metadata                     # 全量形态：遍历全部 catalog 条目（退出码恒 0）
baton metadata opencode            # 单 provider 形态（退出码反映该次采集：0 / 2 / 4）
baton metadata opencode --workdir . --json
```

只读探测一个 provider 支持的 **models / agents / skills / commands /
thought_levels** 五类能力：

- 默认输出人类可读格式（分节布局）；`--json` 输出给 server / 程序消费的稳定契约。
- `--workdir` 采集该目录下的能力视图（项目级配置叠加）；缺省用中立目录
  （`$BATON_HOME/baton/metadata-sandbox/`），只加载全局配置。
- 双通道采集：ACP 主通道 + opencode 专属补充通道（serve --stdio 临时实例），
  类别权威 + 并集补齐 + 来源标注；补充通道失败自动降级为 warning。
- `thought_levels` 只来自 ACP 主通道（采集时缺省模型的推理力度档位选择器，
  换模型后的档位差异看 `models[].variants`——补充通道按每模型解析该字段）。
- 输出不含模型供应商密钥、SKILL.md 正文、agent 权限矩阵等大对象。
- 字段契约、退出码矩阵、超时参数详见 [metadata 协议](docs/metadata.md)。
### sync（扩展配置同步）

```bash
baton sync --manifest staging/manifest.json [--provider opencode]... [--dry-run] [--json] [--home <dir>]
```

- 读 podium 生成的 manifest，按布局表把 MCP / AGENTS.md / skills
  写入各 provider 的原生配置文件；**不连 server、不 spawn 任何 agent**，
  纯本地文件操作；
- 三种写入方式：整文件重写（AGENTS.md）、键级合并（各家配置文件里的 MCP 段，
  其他键原样保留）、目录对齐（`~/.agents/skills` 等，清单外一律不动）；
- 每次修改 / 删除前自动备份 `<名字>.conductor-bak`；写入均为原子替换；
- 退出码：0 全部成功 / 2 manifest 不存在或非法 / 4 有目标写入失败；
- 详见 `docs/provisioning.md`。


## 文档

- [架构说明](docs/architecture.md)
- [上报协议 v1](docs/report-protocol-v1.md)
- [provider catalog 参考](docs/providers.md)
- [metadata 协议](docs/metadata.md)
- [扩展配置同步（布局表与 manifest 契约）](docs/provisioning.md)
