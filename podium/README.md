# Podium

Podium is Conductor's local service. It stores sessions and templates in
SQLite, exposes HTTP and WebSocket APIs, starts Baton processes, and serves the
Musical web interface when web assets are available.

## Installation

Podium is a uv workspace member. From the repository root:

```bash
uv sync
uv run podium --help
```

## Start the service

```bash
uv run podium serve
```

The default data root is `$HOME/.conductor/podium`. Use `PODIUM_HOME` to select
an isolated data root for development or testing. Podium prints the effective
database, log, and listening addresses at startup.

Musical and Podium are packaged independently. Podium looks for web assets in
the configured web root, the installed Musical package, or the development
workspace. The API remains available when no web assets are found; web routes
return 404 in that case.

To serve an explicit asset directory:

```bash
uv run podium serve --webroot /path/to/web-dist
```

## Sign in and enable remote access

On Linux, Podium does not require Stand. Keep `podium serve` running, then use
a second terminal for the account and remote-access commands:

```bash
podium account login --site https://conductor.example --no-browser
# Open the printed link on any device and confirm code AB3DEFGH.
podium account status
podium remote enable
podium account status
```

The login command prints a Site link and waits for browser approval. The Site
page supports the password, Google, GitHub, and configured OIDC methods enabled
by that deployment. Login stores a personal access token but leaves remote
access disabled. `podium remote enable` then registers this Podium, stores its
separate reverse-tunnel credential, and connects it to Site. Use
`podium remote disable` to stop the tunnel without signing out, or
`podium account logout` to remove this Podium registration, revoke this
installation's account token, and clear its local account record.

`--site` selects the Site origin; `--host` and `--port` select the already
running local Podium management endpoint. Use `--no-browser` on a headless
machine. The login command still waits for approval and exits with a nonzero
status on rejection, expiry, timeout, or an unreachable service.

## Connect an MCP client

Podium serves a fixed set of session and template tools through Streamable HTTP at `/mcp`. A local client can use this connection entry, with the port changed to the effective listening port printed at startup:

```json
{
  "mcpServers": {
    "podium": {
      "type": "http",
      "url": "http://127.0.0.1:4099/mcp"
    }
  }
}
```

If Podium authentication is enabled, configure the client to send the same Basic or Bearer authorization header used for the REST API. Do not put the credential in a repository file.

After the client initializes the connection, it discovers all 12 tools through `tools/list`. For a direct JSON-RPC call, send both accepted response media types and the negotiated protocol version:

```bash
curl -sS -X POST http://127.0.0.1:4099/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'MCP-Protocol-Version: 2025-11-25' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_sessions","arguments":{"limit":5}}}'
```

See [the API manual](docs/api.md#23-inbound-streamable-http-mcp) for initialization, authentication, all tool fields, results, errors, and examples for every tool.

`create_session` returns immediately. Pass its returned `session_id` and `turn_id` to `get_turn` with `monitor: true` to follow that turn over a Server-Sent Events stream instead of polling: the stream carries turn-status snapshots, the agent's message content, and the ordinary final `get_turn` result, and ends when the turn reaches a terminal status. Monitoring is optional; an ordinary JSON `get_turn` call stays unchanged. See [Turn monitoring over SSE](docs/api.md#232a-turn-monitoring-over-sse) for the stream format, the two notification types, cursor resume after a disconnect, and the client timeout settings a long-lived monitor needs.

## Responsibilities

Podium owns:

- session, turn, job, message, artifact, queue, and template persistence;
- all write-time validation for its resources;
- Baton process creation and result reconciliation;
- client and Baton WebSocket channels;
- provider metadata caching and background refresh;
- local account and remote connection state;
- static web and agent-guide routes.

Read paths consume stored data and do not repeat write validation. Behavior
that depends on provider availability is resolved during execution and is
reported through normal job and turn results.

## Authentication

Podium can protect external API and client WebSocket routes with Basic
authentication, an API token, or both. Internal Baton routes use separate
turn-scoped credentials and loopback checks. Do not place credentials in
repository files, examples, logs, or command history.

See [docs/api.md](docs/api.md) for exact flags, environment variables, routes,
status codes, and WebSocket frames.

## Development checks

From the repository root, run the change-aware Python test selector:

```bash
uv run python tools/run_python_tests.py
uv run ruff check .
uv run ruff format --check .
```

Run focused Podium tests with `uv run pytest podium/tests/<test-file>.py` while
developing a specific area. Use the full workspace test suite only for final
verification or cross-package changes.

## Documentation

- [API manual](docs/api.md)
- [Architecture](docs/architecture.md)
- [Template specification](docs/templates.md)
- [Baton reporting protocol](../baton/docs/report-protocol-v1.md)

The API manual and template specification are authoritative. When an interface
or template rule changes, update those documents first and synchronize the two
served SKILL documents and their contract test in the same change.
