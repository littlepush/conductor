# Extended Configuration Synchronization (baton sync and layout table)
This document is the authoritative specification for baton extension configuration synchronization: layout tables, manifest contracts, the `baton sync` command form, the precise semantics of the three writing methods, result contracts, and engineering details. Podium is responsible for "what to write" (unified model, target separation, distribution scope filtering, deletion of differences, see podium/docs/api.md §21), while baton is responsible for "how to write" (paths, format translation, merge semantics, backup, and atomic writing).
Background: podium unified storage for three types: MCP servers / AGENTS.md / skills. Extension configuration, after changes, generates a manifest file package (temporary directory), spawns `baton sync` to write to each provider's native configuration files. Baton is completely stateless: it does not connect to servers, does not spawn any agents, and does not save any cross-process state; "what has ever been distributed" is recorded by podium's provision_ledger and communicated to baton via the remove list in the manifest.
## 1. Layout Table (CONFIG_LAYOUTS)
Static declarations specify the paths, formats, and writing methods for each provider's three types of configuration targets, released along with the code (`src/baton/provision.py`). The `config_layout` field of `baton metadata` is also generated from here (in JSON form via `config_layout_json()`), with both successful and failed entries included, regardless of whether the collection was successful.
| provider | AGENTS.md | MCP | skills |
| --- | --- | --- | --- |
| opencode | `~/.config/opencode/AGENTS.md` · full file rewrite | `~/.config/opencode/opencode.jsonc` · `opencode-jsonc` · key=`mcp` · merge by key | `~/.agents/skills` · directory alignment |
| kimi | `~/.kimi-code/AGENTS.md` · full file rewrite | `~/.kimi-code/mcp.json` · `kimi-json` · key=`mcpServers` · merge by key | `~/.agents/skills` · directory alignment |
| zcode | `~/.zcode/AGENTS.md` · full file rewrite | `~/.zcode/cli/config.json` · `zcode-json` · key=`mcp.servers` · merge by key | `~/.agents/skills` · directory alignment |
Write method name Chinese-English comparison: **whole-file = rewrite entire file, key-merge = key-level merge, dir-overlay = directory alignment**.
Explanation:
- Public AGENTS.md does not belong to any provider layout. 'shared.agents_md' of the manifest
  Fixed write to '~/.agents/AGENTS.md'. The three AGENTS.md paths in the table only receive their corresponding ones
  Content of provider.
- Opencode's MCP target is 'opencode.jsonc' (JSONC) — tested user on 2026-11-05
  Delete 'opencode.json', and jsonc is the only valid file (OpenCode v2.1.2 works fine).
- The goal of the three companies' skills is to share the same cross-tool shared directory '~/.agents/skills/' (kimi user-level).
  Also, scan '~/.kimi-code/skills/' and enable plugins; the Kimi dedicated directory takes precedence over the shared directory—
  If a user creates a skill with the same name in a dedicated directory, it will overwrite the distributed version of the shared directory; OpenCode has no exclusive version
  The skills directory is not affected). The same physical directory is deduplicated by the resolved absolute path, and only one write per synchronization cycle.
  As a result, it was registered under three families simultaneously.
- Path '~' is kept as-is; 'sync --home<dir>' specifies the expansion datum (default is true '$HOME');
  Semantics independent of 'BATON_HOME'—provider configuration paths do not transition with 'BATON_HOME').
## 2. manifest contract (podium generation, baton consumption)
```json
{
  "manifest_version": 2,
  "generated_at": "2026-11-06T10:00:00 08:00",
  "shared": {
    "agents_md": {"content": "...public content..."}
  },
  "providers": {
    "opencode": {
      "agents_md": {"content": "...opencode content..."},
      "mcp": {
        "entries": [
          {"name": "penpot", "type": "http", "url": "...final value for this entry...", "headers": {}},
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
Key points:
- **Entries are the final values of each provider**: Base overrides do not enter batons
  Contracts—all differentiation computation is done in Podium ("overwrite if needed, use base otherwise"), and baton is only used
  Format translation without overriding mechanisms.
- 'shared.agents_md' only contains the public original, fixed to '~/.agents/AGENTS.md';
  `providers. <name>.agents_md' contains only the original text of the provider. baton does not merge two texts.
- Only include providers and dimensions that are "available for this round": a certain dimension key missing = does not touch that type of target
  (The key is only present when the cleanup command with delete action appears.) This rule guarantees a fresh install (list empty)
  Zero write.
- The cleanup command for 'agents_md' is '{"remove": true}'. Podium is only version 2
  Successfully managed targets generate this directive; Version 1 left over from the provider registry does not generate a delete directive.
- When both 'entries' (or 'items') and 'remove' in 'mcp' / 'skills' are empty
  Keys must be omitted (structure check rejects null keys).
- The 'source' of skills is the relative path to the directory where the manifest is located (reject absolutes).
  The path is '.. ' crossing the line).
- Names not included in the layout table inside 'providers' → The provider result 'ok=false'
  (error note not included), exit code 4.
- 'manifest_version' is currently 2; version 1 will be rejected to prevent old Batons from ignoring public targets
  Returns success. Both components are released in the same warehouse, with no cross-version compatibility commitment (same policy as the Metadata contract).
### Unified MCP Entries → Native Formats of Each Provider (Translator)
Unified form: `http` = `url` required, `headers` optional; `stdio` = `command` required (array of strings), `env` optional. Translation result:
| Field | opencode-jsonc | kimi-json | zcode-json |
| --- | --- | --- | --- |
| http·type key | `{"type": "remote", "url", "enabled": true}` | `{"transport": "http", "url"}` | `{"type": "http", "url", "protocolVersion": "legacy"}` |
| http·headers | Only write `headers` if not empty | Only write `headers` if not empty | Only write `headers` if not empty |
| stdio·type key | `{"type": "local", "command": [array], "enabled": true}` | `{"command": "first element", "args": [the rest]}` | `{"command": "first element", "args": [the rest]}` |
| stdio·env | Only write `env` if not empty | Only write `env` if not empty | Only write `env` if not empty |
- OpenCode always writes entry-level '"enabled": true' (Design D14): OpenCode native article band
  enabled boolean key, overlapping semantics with podium entry-level enabled; Pause/enable only by podium
  Expression (entries with 'enabled=false' do not enter manifest), and the submitted entry is always enabled.
- zcode http's 'protocolVersion: "legacy"' is taken from native form tested locally
  (Penpot entry, zcode 3.15.x).
- zcode stdio implemented according to Zed convention 'command' / 'args'—**pending verification** (no instance on this machine;
  Missing condition: manually configure a stdio server in zcode to observe 'cli/config.json' and write it
  form). The 'command' string 'args' array form of kimi stdio is taken from local tests
  (kimi 2.4.1).
## 3. `baton sync` command
```
baton sync --manifest <path to manifest.json> [--provider x]... [--dry-run] [--json] [--home <dir>]
```
| Parameter | Description |
| --- | --- |
| `--manifest` | Required. Path to the sync material file; the skills package resolves relative paths based on the directory where the manifest is located |
| `--provider` | Limits the provider target for this run, can be specified multiple times; the value must be a name listed in the layout table (not listed → exit code 2). Public targets are always processed, providers listed in the manifest but not specified will not be processed this run |
| `--dry-run` | Computes all actions without writing to disk; the result structure is isomorphic to actual execution (action is `planned`) |
| `--json` | Machine-readable result (§5); default is human-readable (one line per provider per target: path  action  description) |
| `--home` | Base path for expanding `~` in the layout table (default is the actual `$HOME`; used for testing and isolation) |
Exit Code Matrix:
| Code | Scenario |
| --- | --- |
| 0 | All targets succeeded |
| 2 | manifest does not exist / is invalid / `--provider` is not included in the layout table |
| 4 | One or more targets failed to write (other targets are unaffected, executed individually); or the manifest contains layout tables with providers not included |
## 4. The Precise Semantics of Three Writing Methods
### 4.1 Whole-File Rewrite (whole-file) — AGENTS.md
- `shared.agents_md` is written to `~/.agents/AGENTS.md`; the provider's `agents_md` is written to the corresponding path in the layout table. The two types of targets are executed separately and are not merged.
- When the manifest provides `{content}`: if the calculated content matches the existing file → `unchanged` (zero write, zero backup); if not → backup, atomic rewrite → `written`.
- When the manifest provides `{"remove": true}`: backup and then delete the target file → `removed`; if the target file does not exist → also report `removed` (detail explains "Target file does not exist, treated as already cleaned"), allowing the upper-level cleanup command to converge without infinite replay.
- Newly written files have permissions 0600 (may contain tokens / internal network information).
### 4.2 Key-Level Merging (key-merge) — MCP Section Embedded in Large Configuration File
Hosted entry identification (baton does not maintain historical state, relies on manifest to carry it):
- Names in the manifest `entries` → write into the target key after translating into a unified form;
- Names in the manifest `remove` list → delete from the target key;
- Other entries (handwritten by the user) → remain unchanged, preserved at the byte level.
Three-stage analysis of reading the original file (gradual degradation):
1. File does not exist → Treat as an empty object (considered new, merge and write back normally);
2. `json.loads` fails (JSONC with comments is normal, not an exception) → Strip `//` line comments and `/* */` block comments and retry (scan character by character, do not mistakenly delete `//` inside string literals);
   If successful → Merge and write back normally, with details noting "original file contained comments, comments lost after rewrite, backup can restore";
3. Still fails after stripping comments → Mark this target as `failed` (details indicate manual processing required), **do not write any content** — failure to parse means other user keys cannot be guaranteed to be preserved, never reconstruct the entire file.
The modified data has the same depth as the original data → `unchanged`, skip writing (preserve the user's manual formatting and comments). Write back as standard JSON (`indent=2`, `ensure_ascii=false`, ending with a newline); new file permissions 0600, existing file retains original permission bits.
### 4.3 Directory Alignment (dir-overlay) — skills
Compare the file tree for each name in the list one by one (check each file for existence, size, and content hash):
- The leaves of skills are the entire directory (source directory → `<target directory>/<name>/`).
- Exact match → skip (unchanged); replace only if different: directory replacement follows three steps: "rename old directory to temporary name → put new directory in place → delete old directory" (replacement window is in milliseconds, agent may be reading SKILL.md).
- Names listed in `remove` are deleted from the target directory/files (only managed names, unmanaged content remains untouched);
  entries not in the list are always kept in the directory.
- All target permissions are unified: directories 0755 / files 0644 (ignore permissions recorded in the package—this is a rule on the podium unpacking side; baton sets permissions uniformly when writing to disk).
- Result detail looks like: "wrote n, removed m, kept k unmanaged entries."
## 5. Result Contract (`--json`)
```json
{
  "baton_version": "1.0.0",
  "generated_at": "2026-11-06T10:00:00 08:00",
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
         "detail": "Backup → AGENTS.md.conductor-bak"},
        {"kind": "mcp", "path": "/abs/opencode.jsonc", "action": "unchanged", "detail": ""},
        {"kind": "skills", "path": "/abs/.agents/skills", "action": "unchanged", "detail": ""}
      ],
      "error": null
    }
  ]
}
```
- When the manifest has no common targets, `shared` is `null`; when there are common targets, `shared` reports the execution result of `~/.agents/AGENTS.md`. Failure of a common target will set the exit code to 4.
- Each provider always reports all three types of targets: dimensions not supported by the layout table and dimensions for which the manifest has no content of that type are marked as `skipped` (the detail distinguishes between "this provider does not support this dimension" / "manifest has no content of this type this round").
- The values of `action` are: `written` (changed and written), `unchanged` (no change after computation), `removed` (target files or directories deleted according to cleanup instructions), `skipped` (no targets to process), `failed` (write failed, detail includes reason); with `--dry-run`, written / removed become `planned`, while unchanged / skipped / failed remain unchanged.
- **Results include only names and paths; no configuration values will be echoed** (URLs, tokens, environment variables never appear).
- If the same path is declared by multiple providers (the three `~/.agents/skills`), physical operations are performed only once, and the results are attributed to each provider.
## 6. Engineering Details
- **Atomic write**: Write all targets first to a temporary file in the same directory (`<name>.tmp-<random>`), then use `os.replace`; clean up temporary files if it fails.
- **Pre-write backup**: Copy existing files that are about to be modified or deleted to `<original filename>.conductor-bak` (single rolling, always the original state before the most recent write); unchanged files do not generate backups.
- **Three-step directory rename**: Copy new content first to `<name>.new-<random>` in the target directory, rename the old directory to `<name>.old-<random>` to make way, then rename the new directory into place in one step, and finally delete the old directory; if it fails midway, rename the old directory back to its original name.
- **Permission layering**: MCP target files and AGENTS.md freshly written 0600; skills directory tree 0755 / 0644.
## 7. Test Records (According to the providers.md specification: include version numbers in conclusions, clearly state missing conditions for pending items)
| Date | Conclusion |
| --- | --- |
| 2026-11-05 | opencode v2.1.2: Works normally after the user deletes `opencode.json`, with `opencode.jsonc` being the only effective file; top-level `$schema` `mcp` key, actual test entries (doubao-search = local, penpot = remote) all have native `enabled` boolean key → translator always writes `enabled: true` (D14) |
| 2026-11-05 | kimi 2.4.1: `~/.kimi-code/mcp.json` only contains a single top-level key `mcpServers`; actual test http entry format `{"transport": "http", "url": ...}`, stdio entry format `{"command": "<string>", "args": [...]}` |
| 2026-11-05 | zcode 3.15.x: `~/.zcode/cli/config.json` carries business keys such as `plugins` / `skills` / `mcp.servers`; actual test http entry format `{"type": "http", "url": ..., "protocolVersion": "legacy"}` |
## 8. Pending Inspection Checklist
| Item | Missing Condition | Current Handling |
| --- | --- | --- |
| zcode stdio entry native form | Manually configure a stdio server in zcode and observe the form written in `cli/config.json` | Translate according to Zed convention `command` / `args`; after confirmation, adjust the translator based on actual tests |
| Whether opencode local `env` key and remote `headers` key are consumed | Configure a server with env / headers on a real machine and observe behavior | Write the field as is (preserve format without breaking) |
| Effectiveness of kimi / zcode global AGENTS.md | Change a command and observe agent behavior changes | File exists and is in command form; manually confirm during podium-side migration |
| Support of kimi mcp.json entries for `env` / `headers` | Kimi documentation or actual test | Only write if translator is not empty, to be confirmed |
