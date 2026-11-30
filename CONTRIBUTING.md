# Contributing to Conductor

Thank you for your interest in Conductor. This document explains how to propose changes.

## How changes are merged

The canonical development of Conductor happens in a private GitLab repository, and the GitHub repository `littlepush/conductor` is a read-only mirror of its main branch. Nothing is merged on GitHub directly.

1. Fork this repository and create a branch in your fork.
2. Open a pull request against `littlepush/conductor:main`.
3. The check workflow runs three jobs on your pull request: `python`, `musical`, and `stand`. All three must pass.
4. A maintainer reviews the pull request. When it is approved, the maintainer imports your original commits into the internal repository and merges them there.
5. The mirror pushes the merged main branch back to GitHub. Once your commits are reachable from main, GitHub automatically marks the pull request as merged.

Do not push to this repository's main branch, and do not expect a GitHub-side merge button to be used.

## What the check jobs run

- `python` (Ubuntu): installs dependencies with uv, runs the Python tests selected for your change (the full suite on main), then `ruff check` and `ruff format --check`.
- `musical` (Ubuntu): `npm ci`, `npm run lint`, `npm run test`, `npm run check`, and `npm run build` in `musical/frontend`. Node.js 22 is used.
- `stand` (macOS): `swift build --package-path stand` and `swift test --package-path stand`.

Two test groups do not run on GitHub: the visual comparison tests, which need locally rendered reference images, and the iOS simulator tests, which run on internal infrastructure.

## Requirements for your changes

- Write all documentation, comments, commit messages, and user-facing text in English.
- Follow the code rules in `AGENTS.md`: PEP 8 with ruff formatting, type annotations on every function, and tests for each functional change.
- Do not commit credentials, internal server addresses, or personal data.
- Use Conventional Commit messages that state what changed and why.

## Reporting issues

Open an issue in this repository for bugs and feature requests. Include the package version you are running, the platform, and steps to reproduce.
