# Conductor

[![check](https://github.com/littlepush/conductor/actions/workflows/check.yml/badge.svg)](https://github.com/littlepush/conductor/actions/workflows/check.yml)

Conductor coordinates multi-agent workflows through reusable templates. A local server stores sessions and artifacts, agent adapters execute turns, and web and native clients present the same session state.

Contributions are welcome; see [CONTRIBUTING.md](CONTRIBUTING.md) for how changes are reviewed and merged.

## Components

| Component | Responsibility |
| --- | --- |
| [Podium](podium/README.md) | Local SQLite storage, orchestration, HTTP APIs, and WebSocket streams. |
| [Baton](baton/README.md) | Agent-provider adapters and the reporting protocol used by Podium. |
| [Musical](musical/README.md) | React and Vite web client served by Podium under `/web/`. |
| [Stand](stand/README.md) | macOS menu-bar host and DMG assembly. |
| Conductor site (`conductor-site` repository) | Optional account, device authorization, public site pages, and remote proxy service. |

The Python packages form one uv workspace. Stand is a Swift package.

The separate `conductor-site` repository owns the public service and its authoritative protocol at `docs/api.md`. This repository retains the Podium connector and its loopback-only local management API. The `conductor-shell` repository pins exact site and product commits for internal CI and deployment.

## Build from source

Requirements: Python 3.11 or later, [uv](https://docs.astral.sh/uv/), Node.js 20.19 or later for Musical, and Xcode for Stand or C Major.

```sh
uv sync
uv run podium serve
```

Build Musical before assembling release packages:

```sh
cd musical/frontend
npm ci
npm run lint
npm run test
npm run check
npm run build
```

Build the PyInstaller applications:

```sh
uv run pyinstaller baton.spec
uv run pyinstaller podium.spec
```

Package assembly and installation are documented in [installer/README.md](installer/README.md). The macOS application build is documented in [stand/README.md](stand/README.md).

## Development checks

```sh
uv run python tools/run_python_tests.py
uv run ruff check .
uv run ruff format --check .
```

Run `uv run pytest` for final validation or a change that affects several packages.

## Documentation

[docs/documentation-inventory.md](docs/documentation-inventory.md) records the destination of every document in the public-candidate baseline. All new and updated repository documentation must be written in English.

## Versioning

All Python packages and the frontend share one `X.Y.Z` version. Run `./tools/sync-versions.sh <version>` to update every version source. See [VERSION.md](VERSION.md).

## License

Conductor is licensed under the MIT License. See [LICENSE](LICENSE).
