// U7 fixture 数据：S2.6（文件查看·代码）/ S2.7（终端面板）/ S2.8（文件查看·md 预览）
// 三个页面态的确定性数据。底层页面复用 U6 的 S2 waiting_human 时间线
//（FIXTURE_S2：设计稿三张图背景同为该状态）。
//
// 与设计稿的数据出入（留档 calibration/u7/README）：
// - 目录树排序按 api.md §13.1（目录在前、同类型按名排序），设计稿把展开的
//   目录画在前面（podium/src 先于 baton/designs/tests）——实现按服务端口径；
// - S2.8 页签设计稿两个都写 "SOURCE"，按 design-spec §语法高亮实现为
//   PREVIEW / SOURCE（首个即激活的 PREVIEW）；
// - 终端页签 "zsh · devbox" 的 shell 名服务端拿不到（hello 帧只有
//   version/protocol/pid），真实态页签显示服务器名，fixture 按定稿图复刻。

import type { FsContentResponse, FsListResponse } from "../lib/api/types";
import type { FileViewerFixtureData, TerminalFixtureData } from "../features/console/consoleFixture";
import { useTerminalSessionsStore } from "../stores/terminalSessions";

const WORKDIR = "~/Projects/conductor";
const CHIP = "devbox · ~/Projects/conductor";

// ---------- S2.6：代码文件查看（src/routes/providers.ts） ----------

const PROVIDERS_TS = `// GET /api/providers — light cached list (TTL 300s)
import { Hono } from "hono"
import { collectMetadata } from "./metadata"

export function registerProviderRoutes(app: Hono) {
  app.get("/api/providers", async (c) => {
    const refresh = c.req.query("refresh") === "true"
    const meta = await collectMetadata({ refresh })
    return c.json({
      baton_version: meta.baton_version,
      generated_at: meta.generated_at,
      providers: meta.providers.map(toLightEntry),
    })
  })`;

/** 单层列目录响应（api.md §13.1 排序由调用方保证：目录在前、同类型按名称）。 */
function fsDir(path: string, parent: string | null, names: string[]): FsListResponse {
  return {
    path,
    parent,
    truncated: false,
    entries: names.map((name) => ({
      name,
      type: name.includes(".") ? ("file" as const) : ("dir" as const),
      size: name.includes(".") ? 1204 : null,
      modified_at: "2026-10-25T12:00:00.000Z",
    })),
  };
}

/** 目录树（api.md §13.1 排序：目录在前、同类型按名称）。 */
function fsTree(): Record<string, FsListResponse> {
  const dir = fsDir;
  return {
    "": dir("", null, ["baton", "designs", "podium", "src", "tests", "AGENTS.md", "pyproject.toml", "README.md"]),
    baton: dir("baton", "", ["src", "pyproject.toml", "README.md"]),
    designs: dir("designs", "", ["web"]),
    podium: dir("podium", "", []),
    src: dir("src", "", ["conductor"]),
    tests: dir("tests", "", ["test_sessions.py"]),
    "src/conductor": dir("src/conductor", "src", ["routes"]),
    "src/conductor/routes": dir("src/conductor/routes", "src/conductor", [
      "providers.ts",
      "sessions.ts",
      "server.ts",
    ]),
  };
}

function fsContents(): Record<string, FsContentResponse> {
  return {
    "src/routes/providers.ts": {
      path: "src/routes/providers.ts",
      name: "providers.ts",
      // 4.1 kB = 4200 B（设计稿 meta；fixture 响应字段独立指定，与正文长度无关）
      size: 4200,
      binary: false,
      encoding: "utf-8",
      lines: 212,
      truncated: false,
      content: PROVIDERS_TS,
    },
  };
}

const FILE_VIEWER_CODE: FileViewerFixtureData = {
  path: "src/routes/providers.ts",
  workdir: WORKDIR,
  chip: CHIP,
  tree: fsTree(),
  contents: fsContents(),
};

// ---------- S2.8：markdown 文件查看（README.md · PREVIEW 激活） ----------

const README_MD = `# conductor

多 Agent CLI 的 workflow 编排器 —— 本地服务端 podium 按 turn 驱动 baton，把各家 agent 包装成统一协议。

## 组成

- **podium** — 本地服务端（讲台）：会话存储（SQLite）· HTTP + WebSocket API · 按 turn spawn baton
- **baton** — agent wrapper（指挥棒）：包装各 CLI agent，统一协议上报
- **conductor** — 编排核心与 Web UI（指挥家）：workflow 引擎 + 本界面

## 快速开始

\`\`\`
$ uv sync
$ uv run podium serve --port 7890
\`\`\`

打开 http://localhost:7890 进入本界面。`;

const FILE_VIEWER_MD: FileViewerFixtureData = {
  path: "README.md",
  workdir: WORKDIR,
  chip: CHIP,
  tree: fsTree(),
  contents: {
    ...fsContents(),
    "README.md": {
      path: "README.md",
      name: "README.md",
      // 3.2 kB = 3300 B（设计稿 meta）
      size: 3300,
      binary: false,
      encoding: "utf-8",
      lines: 86,
      truncated: false,
      content: README_MD,
    },
  },
};

// ---------- s2-10：PREVIEW 全能力走查（2026-11-06 用户反馈修复的验证态） ----------
// GFM 表格 / mermaid 图 / 语言围栏高亮 / 任务列表 / 图片文件预览一次看全。
// 不进 visual/manifest.mjs（无像素基线），只供浏览器人工走查与测试。

const RICH_MD = `# PREVIEW 能力走查

GFM 表格（2026-11-06 修复：原先塌成竖线原文）：

| 包 | 版本所在文件 |
| --- | --- |
| conductor（根） | src/conductor/__init__.py |
| baton | baton/src/baton/__init__.py |
| podium | podium/src/podium/__init__.py |

mermaid 图（2026-11-06 接入，与消息区同一套分流）：

\`\`\`mermaid
flowchart LR
  A[浏览器] --> B[podium]
  B --> C[baton]
  C --> D[agent CLI]
\`\`\`

语言围栏走 highlight.js：

\`\`\`python
def greet(name: str) -> str:
    return f"hello {name}"
\`\`\`

任务列表与删除线：

- [x] GFM 表格渲染
- [x] mermaid 渲染
- [ ] ~~binary 文件无法预览~~ → 图片文件已走 raw 端点预览

> 引用块：排版仍走抽屉自己的 .markdown 规则，S2.8 像素基线不受影响。
`;

// 160×90 三色带 PNG（走查用示意图，脚本生成后内联成 dataURL）
const WALKTHROUGH_PNG =
  "data:image/png;base64," +
  "iVBORw0KGgoAAAANSUhEUgAAAKAAAABaCAIAAACwpMoFAAABT0lEQVR4nO3RsUkFQAAE0S3F0gxtwsSCbOO3Y2JuCQfCMPpvllfAwG6fjzwzvyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyCo74+XPLHpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1F7f3/JrX39+HdzB6eBr2fed18EdnA6+ln3feR3cwenga9n3ndfBHZwOvpZ933kd3MHp4GvZ953XwR2cDr6Wfd95HdzB6eBr2fed18EdnA6+ln3feR3cwenga9n3ndfBHZz/fPAPLfi3ox8e0WAAAAAASUVORK5CYII=";

const FILE_VIEWER_RICH: FileViewerFixtureData = {
  path: "docs/walkthrough.md",
  workdir: WORKDIR,
  chip: CHIP,
  // 树在共享 fsTree 基础上加 docs/（不动共享树：S2.6 / S2.8 的像素基线靠它稳定）
  tree: {
    ...fsTree(),
    "": fsDir("", null, ["baton", "designs", "docs", "podium", "src", "tests", "AGENTS.md", "pyproject.toml", "README.md"]),
    docs: fsDir("docs", "", ["bands.png", "walkthrough.md"]),
  },
  contents: {
    ...fsContents(),
    "docs/walkthrough.md": {
      path: "docs/walkthrough.md",
      name: "walkthrough.md",
      size: 1400,
      binary: false,
      encoding: "utf-8",
      lines: 34,
      truncated: false,
      content: RICH_MD,
    },
    // 图片文件：content 端点口径 binary=true / content=null（raw 端点的数据源形态）
    "docs/bands.png": {
      path: "docs/bands.png",
      name: "bands.png",
      size: 812,
      binary: true,
      encoding: null,
      lines: 0,
      truncated: false,
      content: null,
    },
  },
  blobs: { "docs/bands.png": WALKTHROUGH_PNG },
};

// ---------- S2.7：终端面板 ----------

const TERMINAL: TerminalFixtureData = {
  label: "zsh · devbox",
  serverChip: "devbox",
  lines: [
    [
      { text: "littlepush@devbox", tone: "accent" },
      { text: ":~", tone: "info" },
      { text: "$", tone: "accent" },
      { text: " cd Projects/conductor && git status --short", tone: "primary" },
    ],
    [
      { text: " M", tone: "err" },
      { text: " src/routes/providers.ts", tone: "secondary" },
    ],
    [
      { text: "??", tone: "err" },
      { text: " designs/conductor-web.pen", tone: "secondary" },
    ],
    [
      { text: "littlepush@devbox", tone: "accent" },
      { text: ":~/Projects/conductor", tone: "info" },
      { text: "$", tone: "accent" },
    ],
  ],
};

/** 终端面板开（S2.7）：terminalSessions store 内存态（多实例方案 §4.7，
 *  开合不持久化；fixture 态直接置 open，面板渲染静态输出复刻定稿图）。 */
export function seedTerminalOpen(): void {
  useTerminalSessionsStore.setState({ open: true });
}

export { FILE_VIEWER_CODE, FILE_VIEWER_MD, FILE_VIEWER_RICH, TERMINAL };
