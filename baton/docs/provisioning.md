# 扩展配置同步（baton sync 与布局表）

这个文件是 baton 扩展配置同步的权威规范：布局表、manifest 契约、`baton sync`
命令形态、三种写入方式的精确语义、结果契约与工程细节。podium 负责「该写什么」
（统一模型、目标分离、分发范围过滤、删除差集，见 podium/docs/api.md §21），
baton 负责「怎么写」（路径、格式翻译、合并语义、备份与原子写）。

背景：podium 统一存储 MCP 服务器 / AGENTS.md / skills 三类
扩展配置，变更后生成 manifest + 文件包（暂存目录），spawn `baton sync` 写入
各 provider 的原生配置文件。baton 全程无状态：不连 server、不 spawn 任何
agent、不保存任何跨进程状态；「曾经分发过什么」由 podium 的 provision_ledger
记录，经 manifest 的 remove 清单传达给 baton。

## 1. 布局表（CONFIG_LAYOUTS）

静态声明每个 provider 三类配置目标的路径、格式与写入方式，随代码发布
（`src/baton/provision.py`）。`baton metadata` 的 `config_layout` 字段也从
这里产出（JSON 形态经 `config_layout_json()`），成功与失败条目都携带，
与采集是否成功无关。

| provider | AGENTS.md | MCP | skills |
| --- | --- | --- | --- |
| opencode | `~/.config/opencode/AGENTS.md` · 整文件重写 | `~/.config/opencode/opencode.jsonc` · `opencode-jsonc` · key=`mcp` · 键级合并 | `~/.agents/skills` · 目录对齐 |
| kimi | `~/.kimi-code/AGENTS.md` · 整文件重写 | `~/.kimi-code/mcp.json` · `kimi-json` · key=`mcpServers` · 键级合并 | `~/.agents/skills` · 目录对齐 |
| zcode | `~/.zcode/AGENTS.md` · 整文件重写 | `~/.zcode/cli/config.json` · `zcode-json` · key=`mcp.servers` · 键级合并 | `~/.agents/skills` · 目录对齐 |

写入方式名中英对照：**whole-file = 整文件重写、key-merge = 键级合并、
dir-overlay = 目录对齐**。

说明：

- 公共 AGENTS.md 不属于任何 provider 布局。manifest 的 `shared.agents_md`
  固定写入 `~/.agents/AGENTS.md`。表内三条 AGENTS.md 路径只接收对应
  provider 的内容。
- opencode 的 MCP 目标是 `opencode.jsonc`（JSONC）——2026-11-05 实测用户已
  删除 `opencode.json`，jsonc 为唯一生效文件（opencode v2.1.2 正常工作）。
- 三家的 skills 目标是同一个跨工具共享目录 `~/.agents/skills/`（kimi 用户级
  另扫描 `~/.kimi-code/skills/` 与启用插件，kimi 专属目录优先于共享目录——
  用户在专属目录手建同名 skill 会盖住共享目录的分发版本，opencode 无专属
  skills 目录不受影响）。同一物理目录按解析后绝对路径去重，一轮同步只写一次，
  结果同时归到三家名下。
- 路径保留 `~` 原样存储；`sync --home <dir>` 指定展开基准（缺省真实 `$HOME`；
  语义与 `BATON_HOME` 无关——provider 配置路径不随 `BATON_HOME` 转移）。

## 2. manifest 契约（podium 生成，baton 消费）

```json
{
  "manifest_version": 2,
  "generated_at": "2026-11-06T10:00:00+08:00",
  "shared": {
    "agents_md": {"content": "…公共内容…"}
  },
  "providers": {
    "opencode": {
      "agents_md": {"content": "…opencode 内容…"},
      "mcp": {
        "entries": [
          {"name": "penpot", "type": "http", "url": "…该家最终值…", "headers": {}},
          {"name": "runner", "type": "stdio", "command": ["npx", "-y", "r"], "env": {}}
        ],
        "remove": ["old-server"]
      },
      "skills": {
        "items": [{"name": "glab-cli", "source": "skills/glab-cli/"}],
        "remove": ["old-skill"]
      }
    }
  }
}
```

要点：

- **条目是各 provider 的最终值**：覆盖机制（base + overrides）不进入 baton
  契约——差异化计算全在 podium（「有覆盖用覆盖，否则用 base」），baton 只做
  格式翻译，不感知覆盖机制。
- `shared.agents_md` 只包含公共原文，固定写入 `~/.agents/AGENTS.md`；
  `providers.<name>.agents_md` 只包含该 provider 的原文。baton 不合并两份文本。
- 只包含「本轮有事可做」的 provider 与维度：某维度键缺席 = 不碰该类目标
  （含删除动作的清理指令出现时键才在）。这条规则保证全新安装（清单全空）
  零写入。
- `agents_md` 的清理指令形态是 `{"remove": true}`。Podium 只为版本 2
  已成功管理的目标生成该指令；版本 1 留下的 provider 登记不会生成删除指令。
- `mcp` / `skills` 的 `entries`（或 `items`）与 `remove` 均空时
  键必须省略（结构校验拒绝空键）。
- skills 的 `source` 是相对 manifest 所在目录的相对路径（拒绝绝对
  路径与 `..` 越界）。
- `providers` 内出现布局表未收录的名字 → 该 provider 结果 `ok=false`
  （error 说明未收录），退出码 4。
- `manifest_version` 目前为 2；版本 1 会被拒绝，避免旧 Baton 忽略公共目标后
  返回成功。两个组件同仓发布，不做跨版本兼容承诺（与 metadata 契约同一策略）。

### 统一 MCP 条目 → 各家原生格式（翻译器）

统一形态：`http` = `url` 必填、可有 `headers`；`stdio` = `command` 必填
（字符串数组）、可有 `env`。翻译结果：

| 字段 | opencode-jsonc | kimi-json | zcode-json |
| --- | --- | --- | --- |
| http·形态键 | `{"type": "remote", "url", "enabled": true}` | `{"transport": "http", "url"}` | `{"type": "http", "url", "protocolVersion": "legacy"}` |
| http·headers | 非空才写 `headers` | 非空才写 `headers` | 非空才写 `headers` |
| stdio·形态键 | `{"type": "local", "command": [数组], "enabled": true}` | `{"command": "首元素", "args": [其余]}` | `{"command": "首元素", "args": [其余]}` |
| stdio·env | 非空才写 `env` | 非空才写 `env` | 非空才写 `env` |

- opencode 恒写条目级 `"enabled": true`（设计 D14）：opencode 原生条目带
  enabled 布尔键，与 podium 条目级 enabled 语义重叠；暂停 / 启用只由 podium
  表达（`enabled=false` 的条目不进 manifest），下发条目恒为启用态。
- zcode http 的 `protocolVersion: "legacy"` 取自本机实测原生形态
  （penpot 条目，zcode 3.15.x）。
- zcode stdio 按 Zed 惯例 `command` / `args` 实现——**待补验**（本机无实例；
  缺的条件：在 zcode 里手工配一条 stdio 服务器观察 `cli/config.json` 写出
  的形态）。kimi stdio 的 `command` 字符串 + `args` 数组形态取自本机实测
  （kimi 2.4.1）。

## 3. `baton sync` 命令

```
baton sync --manifest <manifest.json 路径> [--provider x]... [--dry-run] [--json] [--home <dir>]
```

| 参数 | 说明 |
| --- | --- |
| `--manifest` | 必传。同步材料文件路径；skills 包以 manifest 所在目录为基准解析相对路径 |
| `--provider` | 限定本轮的 provider 目标，可多次；值必须是布局表收录的名字（未收录 → 退出码 2）。公共目标始终处理，manifest 里有而未指定的 provider 本轮不处理 |
| `--dry-run` | 计算全部动作但不写盘，结果结构与正式执行同构（action 取 `planned`） |
| `--json` | 机器可读结果（§5）；默认人类可读（逐 provider 逐目标一行：路径 + 动作 + 说明） |
| `--home` | 布局表路径中 `~` 的展开基准（缺省真实 `$HOME`；测试与隔离用） |

退出码矩阵：

| 码 | 场景 |
| --- | --- |
| 0 | 全部目标成功 |
| 2 | manifest 不存在 / 非法 / `--provider` 未收录布局表 |
| 4 | 一个或多个目标写入失败（其余目标不受影响，逐个执行）；或 manifest 里有布局表未收录的 provider |

## 4. 三种写入方式的精确语义

### 4.1 整文件重写（whole-file）——AGENTS.md

- `shared.agents_md` 写入 `~/.agents/AGENTS.md`；provider 的 `agents_md` 写入
  布局表中的对应路径。两类目标分别执行，不相互合并。
- manifest 给 `{content}`：计算内容与现文件一致 → `unchanged`（零写入、
  零备份）；不一致 → 备份 + 原子重写 → `written`。
- manifest 给 `{"remove": true}`：备份后删除目标文件 → `removed`；目标文件
  本就不存在 → 同样报 `removed`（detail 说明「目标文件不存在，按已清理
  处理」），让上层的清理指令收敛、不无限重放。
- 新写文件权限 0600（可能含令牌 / 内网信息）。

### 4.2 键级合并（key-merge）——嵌在大配置文件里的 MCP 段

托管条目识别（baton 不存历史状态，靠 manifest 携带）：

- manifest `entries` 内的名字 → 按统一形态翻译后写入目标键；
- manifest `remove` 清单内的名字 → 从目标键删除；
- 其余条目（用户手写的）→ 一律不动，字节级保留。

读原文件的三段式解析（逐级降级）：

1. 文件不存在 → 按空对象处理（视为新建，正常合并写回）；
2. `json.loads` 失败（带注释的 JSONC 写法，属常态而非异常）→ 剥离 `//` 行
   注释与 `/* */` 块注释后重试（逐字符扫描、字符串字面量内的 `//` 不误删）；
   成功 → 照常合并写回，结果 detail 注明「原文件含注释，重写后注释丢失，
   备份可恢复」；
3. 剥注释后仍失败 → 该目标记 `failed`（detail 说明需人工处理），**不写入
   任何内容**——无法解析意味着无法保证保留用户的其他键，绝不整文件重建。

修改后的数据与原数据深度相等 → `unchanged`，跳过写入（保住用户手写的格式
与注释）。写回为标准 JSON（`indent=2`、`ensure_ascii=false`、结尾一个换行）；
新文件权限 0600，已有文件保留原权限位。

### 4.3 目录对齐（dir-overlay）——skills

对清单内的名字**逐个**做文件树对比（逐文件存在性 + 大小 + 内容哈希）：

- skills 的叶子是整棵目录（source 目录 → `<目标目录>/<name>/`）。
- 完全一致 → 跳过（unchanged）；不一致才替换：目录用「旧目录改临时名 →
  新目录就位 → 删除旧目录」三步（替换窗口毫秒级，agent 可能正在读
  SKILL.md）。
- `remove` 清单内的名字删除目标目录 / 文件（仅托管名，非托管内容一律不动）；
  清单外的条目与目录永远保留。
- 全部目标权限统一：目录 0755 / 文件 0644（忽略包内记录的权限位——这是
  podium 解包侧的规则，baton 落盘时统一设置）。
- 结果 detail 形如「写入 n 个，移除 m 个，保留非托管条目 k 个」。

## 5. 结果契约（`--json`）

```json
{
  "baton_version": "1.0.0",
  "generated_at": "2026-11-06T10:00:00+08:00",
  "dry_run": false,
  "shared": {
    "ok": true,
    "targets": [
      {"kind": "agents_md", "path": "/home/user/.agents/AGENTS.md",
       "action": "written", "detail": ""}
    ],
    "error": null
  },
  "providers": [
    {
      "provider": "opencode",
      "ok": true,
      "targets": [
        {"kind": "agents_md", "path": "/abs/AGENTS.md", "action": "written",
         "detail": "备份 → AGENTS.md.conductor-bak"},
        {"kind": "mcp", "path": "/abs/opencode.jsonc", "action": "unchanged", "detail": ""},
        {"kind": "skills", "path": "/abs/.agents/skills", "action": "unchanged", "detail": ""}
      ],
      "error": null
    }
  ]
}
```

- manifest 没有公共目标时，`shared` 为 `null`；有公共目标时，`shared` 报告
  `~/.agents/AGENTS.md` 的执行结果。公共目标失败会让退出码变为 4。
- 每个 provider 恒报满三类目标：布局表不支持的维度与 manifest 无该类内容的
  维度都是 `skipped`（detail 区分「该 provider 不支持此维度」/「manifest
  本轮无该类内容」）。
- `action` 取值：`written`（有变更并写入）/ `unchanged`（计算后无变化）/
  `removed`（按清理指令删除了目标文件或目录）/ `skipped`（无可做目标）/
  `failed`（写入失败，detail 带原因）；`--dry-run` 时 written / removed 变为
  `planned`，unchanged / skipped / failed 不变。
- **结果里只有名字与路径，不回显任何配置值**（URL 令牌、环境变量一律不出现）。
- 同一路径被多个 provider 声明（三家的 `~/.agents/skills`）：物理操作只做
  一次，结果同时归到各 provider 名下。

## 6. 工程细节

- **原子写**：全部目标先写同目录临时文件（`<名字>.tmp-<随机>`）再
  `os.replace`；失败清理临时文件。
- **写前备份**：即将修改或删除的现存文件复制为 `<原文件名>.conductor-bak`
  （单份滚动，总是最近一次写入前的原样）；unchanged 不产生备份。
- **目录换名三步**：新内容先复制到目标同目录的 `<名字>.new-<随机>`，旧目录
  改名 `<名字>.old-<随机>` 让位，新目录一次 rename 就位，随后删除旧目录；
  中途失败把旧目录改回原名。
- **权限分层**：MCP 目标文件与 AGENTS.md 新写 0600；skills 目录树 0755 / 0644。

## 7. 实测记录（沿 providers.md 规范：结论带版本号，待补项写清缺什么条件）

| 日期 | 结论 |
| --- | --- |
| 2026-11-05 | opencode v2.1.2：用户删除 `opencode.json` 后正常工作，`opencode.jsonc` 为唯一生效文件；顶层 `$schema` + `mcp` 键，实测条目（doubao-search = local、penpot = remote）均带原生 `enabled` 布尔键 → 翻译器恒写 `enabled: true`（D14） |
| 2026-11-05 | kimi 2.4.1：`~/.kimi-code/mcp.json` 只含 `mcpServers` 一个顶层键；实测 http 条目形态 `{"transport": "http", "url": …}`、stdio 条目形态 `{"command": "<字符串>", "args": […]}` |
| 2026-11-05 | zcode 3.15.x：`~/.zcode/cli/config.json` 承载 `plugins` / `skills` / `mcp.servers` 等业务键；实测 http 条目形态 `{"type": "http", "url": …, "protocolVersion": "legacy"}` |

## 8. 待补验清单

| 项 | 缺的条件 | 当前处理 |
| --- | --- | --- |
| zcode stdio 条目原生形态 | 在 zcode 里手工配一条 stdio 服务器，观察 `cli/config.json` 写出的形态 | 按 Zed 惯例 `command` / `args` 翻译；确认后按实测修正翻译器 |
| opencode local 的 `env` 键、remote 的 `headers` 键是否被消费 | 真机配一条带 env / headers 的服务器观察行为 | 字段照写（保留不破坏格式） |
| kimi / zcode 全局 AGENTS.md 的生效性 | 改一处指令观察 agent 行为变化 | 文件存在且为指令形态； podium 侧迁移时人工确认 |
| kimi mcp.json 条目对 `env` / `headers` 的支持 | kimi 文档或实测 | 翻译器非空才写，待确认 |
