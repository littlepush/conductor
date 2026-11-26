


//








import type { FsContentResponse, FsListResponse } from "../lib/api/types";
import type { FileViewerFixtureData, TerminalFixtureData } from "../features/console/consoleFixture";
import { useTerminalSessionsStore } from "../stores/terminalSessions";

const WORKDIR = "~/Projects/conductor";
const CHIP = "devbox · ~/Projects/conductor";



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



const README_MD = `# conductor

A workflow orchestrator for multiple agent CLIs. The local Podium server drives Baton by turn and presents each agent through one protocol.

## Components

- **podium** — local server: SQLite session storage, HTTP and WebSocket APIs, and Baton process management
- **baton** — agent wrapper: adapts agent CLIs to the shared reporting protocol
- **conductor** — orchestration engine and Web UI

## Quick start

\`\`\`
$ uv sync
$ uv run podium serve --port 7890
\`\`\`

Open http://localhost:7890 to use the interface.`;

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

      size: 3300,
      binary: false,
      encoding: "utf-8",
      lines: 86,
      truncated: false,
      content: README_MD,
    },
  },
};





const RICH_MD = `# Preview walkthrough

GFM table:

| package | version file |
| --- | --- |
| conductor( root ) | src/conductor/__init__.py |
| baton | baton/src/baton/__init__.py |
| podium | podium/src/podium/__init__.py |

Mermaid diagram:

\`\`\`mermaid
flowchart LR
  A[browser] --> B[podium]
  B --> C[baton]
  C --> D[agent CLI]
\`\`\`

Syntax highlighting through a language fence:

\`\`\`python
def greet(name: str) -> str:
    return f"hello {name}"
\`\`\`

Task list and strikethrough:

- [x] GFM table rendering
- [x] mermaid render
- [ ] ~~Binary files cannot be previewed~~ → image files use the raw preview endpoint

> Block quote: the drawer uses its own Markdown rules without affecting the S2.8 visual baseline.
`;


const WALKTHROUGH_PNG =
  "data:image/png;base64," +
  "iVBORw0KGgoAAAANSUhEUgAAAKAAAABaCAIAAACwpMoFAAABT0lEQVR4nO3RsUkFQAAE0S3F0gxtwsSCbOO3Y2JuCQfCMPpvllfAwG6fjzwzvyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyAovyCo74+XPLHpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1PSCoKYXBDW9IKjpBUFNLwhqekFQ0wuCml4Q1F7f3/JrX39+HdzB6eBr2fed18EdnA6+ln3feR3cwenga9n3ndfBHZwOvpZ933kd3MHp4GvZ953XwR2cDr6Wfd95HdzB6eBr2fed18EdnA6+ln3feR3cwenga9n3ndfBHZz/fPAPLfi3ox8e0WAAAAAASUVORK5CYII=";

const FILE_VIEWER_RICH: FileViewerFixtureData = {
  path: "docs/walkthrough.md",
  workdir: WORKDIR,
  chip: CHIP,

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



const TERMINAL: TerminalFixtureData = {
  label: "zsh · devbox",
  serverChip: "devbox",
  lines: [
    [
      { text: "developer@example", tone: "accent" },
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
      { text: "developer@example", tone: "accent" },
      { text: ":~/Projects/conductor", tone: "info" },
      { text: "$", tone: "accent" },
    ],
  ],
};



export function seedTerminalOpen(): void {
  useTerminalSessionsStore.setState({ open: true });
}

export { FILE_VIEWER_CODE, FILE_VIEWER_MD, FILE_VIEWER_RICH, TERMINAL };
