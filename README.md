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

## Managed runtime images

The official managed runtime base image contains Podium, Baton, the tested Codex and OpenCode executables, and the token authentication component. A container starts these installed programs directly; it does not download or install Podium at startup. Deployments must select the official image by its immutable OCI digest rather than by a tag.

Runtime contract version 1 uses `/opt/conductor/bin/runtime-start` as the entry point and runs as user and group `10001:10001`. The entry point verifies `/opt/conductor/runtime-contract.json`, the protected files and executable versions under `/opt/conductor`, token-only authentication support, and the required data and runtime directories before it starts `/opt/conductor/podium/podium serve`. It fixes the managed database, managed mode, token authentication, Baton executable, and automatic-continuation settings; an enterprise image cannot replace those settings through its environment.

The managed runtime uses these paths:

| Path | Contents and lifetime |
| --- | --- |
| `/opt/conductor` | Read-only Podium, Baton, provider executables, authentication component, entry point, and runtime contract. Enterprise image layers must not change or hide this directory. |
| `/data/sessions/<site-session-id>/workspace` | Enterprise work files on the configured shared persistent volume. |
| `/run/conductor/sessions/<site-session-id>/provider-home` | Active provider configuration and native session history for one session. This directory is local to the running Pod and is not shared while provider processes are active. |
| `/data/provider-checkpoints/<site-session-id>/<generation>` | Immutable copies of native provider history created after all session processes stop. These copies allow a later Pod to restore the session. |

Provider configuration files under the isolated provider home refer to `CONDUCTOR_LLM_API_KEY`; they do not contain the Token. Site includes the Token in the private managed task request to Podium. Podium's authentication component prepares the provider configuration and adds the variable only to the environment passed to the job subprocess. Images and checkpoints must not contain an enterprise Token, account Cookie, OAuth access or refresh token, subscription login, or a provider login directory copied from another environment. Managed execution does not open a browser, use device authorization, refresh an account login, or use image-bundled credentials when Token authentication fails.

An enterprise image may add business tools and their dependencies, but its final build stage must inherit the complete official image by digest. For example:

```dockerfile
FROM example.invalid/conductor/runtime@sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef

USER root
RUN apt-get update \
    && apt-get install --no-install-recommends -y <business-package> \
    && rm -rf /var/lib/apt/lists/*

USER 10001:10001
ENTRYPOINT ["/opt/conductor/bin/runtime-start"]
```

The final image must keep the official architecture, entry point, user, base layers, provider versions, and protected files. It must not declare a volume over `/opt/conductor`, `/data`, or a provider authentication directory; replace reserved `PODIUM_`, `BATON_`, or `CONDUCTOR_` environment variables; or copy selected runtime files into an unrelated base image. Site verifies the inherited OCI layers and the files added by the enterprise before it registers the image. A missing official base produces `image_base_mismatch`, an architecture difference produces `image_architecture_mismatch`, and a changed protected file, entry point, user, reserved setting, or runtime contract produces `image_contract_invalid`.

After a task is accepted, a missing Token produces `provider_auth_missing`. Account-based configuration, an unsupported authentication request, or a non-isolated provider directory produces `provider_auth_unsupported`. A provider that rejects the Token produces `provider_auth_failed`, and an effective provider endpoint, model, package, or Token source that differs from the saved session configuration produces `provider_config_conflict`. These errors fail the task; the runtime does not install another provider, switch endpoints, or start an interactive login.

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
