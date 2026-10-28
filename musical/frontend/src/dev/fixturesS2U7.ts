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
import { usePanelsStore } from "../stores/panels";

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
  })
}`;

/** 目录树（api.md §13.1 排序：目录在前、同类型按名称）。 */
function fsTree(): Record<string, FsListResponse> {
  const dir = (path: string, parent: string | null, names: string[]): FsListResponse => ({
    path,
    parent,
    truncated: false,
    entries: names.map((name) => ({
      name,
      type: name.includes(".") ? ("file" as const) : ("dir" as const),
      size: name.includes(".") ? 1204 : null,
      modified_at: "2026-10-25T12:00:00.000Z",
    })),
  });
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

打开 http://localhost:7890 进入本界面。
`;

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

/** 终端面板开（S2.7：>_ 开关状态按服务器记忆，conductor.panels 键位）。 */
export function seedTerminalOpen(): void {
  usePanelsStore.setState({
    byServer: {
      srv_local: { sidebarCollapsed: false, inspectorCollapsed: false, terminalOpen: true },
    },
  });
}

export { FILE_VIEWER_CODE, FILE_VIEWER_MD, TERMINAL };
