# Development Rules

Read and follow this file before changing the repository.

## Repository and environment

Conductor is a uv workspace containing the root package plus Baton, Podium, and Musical. Stand is a separate Swift package. C Major is a Universal Xcode project.

- Manage Python dependencies with `uv`; add a dependency with `uv add <package>`.
- Run Python commands through `uv run`. Do not invoke `python` or `python3` directly.
- Do not introduce `setup.py`, `setup.cfg`, or `requirements.txt`.
- Store temporary files only in a unique subdirectory under `$HOME/.agents/tmp/`.
- Add or update tests for each functional change.
- Keep generated Musical assets out of Git. Only `musical/src/conductor/musical/__init__.py` is tracked.
- Keep the public account, device-authorization, site-page, and remote-proxy service in the separate `conductor-site` repository. This repository owns only the Podium connector, its loopback-only local management API, and the client integrations for that service.

## Web interface changes

Before changing Musical, read `designs/web/README.md`, `design-tokens.md`, `design-spec.md`, `navigation.md`, and `components.md`. Update the Penpot board and export affected approved images before implementing a structural page or control change. Do not raise a pixel-difference threshold to compensate for an obsolete design image. Use documented CSS variables and the shared scrolling component. The separate `conductor-site` repository owns the current S4 site exports and site-specific implementation documentation.

## Code rules

- Follow PEP 8; format with `ruff format` and check with `ruff check`.
- Add type annotations to every function and method.
- Add docstrings and usage examples to public interfaces.
- Use snake case for modules, functions, and variables; Pascal case for classes; and upper snake case for constants.
- Keep imports in standard-library, third-party, and project groups.
- Do not commit debug prints or commented-out blocks.

## Documentation and language

Write all new and updated repository documentation in English. This includes READMEs, protocol manuals, design specifications, skills, generated package instructions, and contributor guidance.

After manually reviewing every documentation change, update `tests/documentation_language_review.json`. Its digest covers every tracked Markdown path and all of its content, including short paragraphs and table cells. Automated character and word checks help find errors but do not replace this manual review.

Code identifiers, comments, docstrings, logs, errors, CLI output, help text, and built-in prompts must also use English. Preserve user input, agent output, and externally defined values verbatim. Any necessary non-English test value must have a path-specific allowance with an English explanation.

Use plain, established software terms. In user-facing errors, state what happened before suggesting a corrective action.

## Validation placement

Validate a resource only at its create or update entry point. Keep one validation implementation in the resource's semantic module and reuse it from validation-only endpoints. Read, query, publish, send, and scheduling paths consume data that passed write-time validation; they may check reference existence but must not repeat business-rule validation. Environment-dependent facts produce runtime results or write-time warnings, not duplicate pre-execution checks.

## Git workflow

- Never modify or commit directly on `main`.
- Use `feat/<description>`, `fix/<description>`, or `doc/<description>` branches.
- Write Conventional Commit messages that state what changed and why.
- Commit each logically complete change separately.
- Update affected documentation in the same branch as the code.
- Do not commit credentials, tokens, private keys, internal addresses, personal data, large binaries, or unrelated logs.

## Required checks

For ordinary changes, run:

```sh
uv run python tools/run_python_tests.py
uv run ruff check .
uv run ruff format --check .
```

Run `uv run pytest` for final validation, cross-package shared changes, or an explicitly requested full check.

For Musical-only changes, run `npm run lint`, `npm run test`, `npm run check`, and `npm run build` from `musical/frontend`. Run `npm run visual` for page milestones after updating approved images, and inspect the page in a browser. Musical requires Node.js 20.19 or later.

For Stand changes, run `cd stand && swift test`. When application or DMG assembly changes, also run `stand/scripts/build-app.sh`. Run platform installation and removal scripts when changing an installer.

Monitor the remote pipeline after pushing and fix any failure before considering the task complete.

## Compliance

- Inject sensitive values through environment variables or secret storage.
- Do not expose internal network details or unsanitized operational data.
- Keep temporary files outside the repository.
- Limit changes to the requested task.
- Confirm license compatibility before adding a third-party dependency.
