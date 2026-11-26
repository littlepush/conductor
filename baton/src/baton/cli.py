"""Cli module."""

from __future__ import annotations

import argparse
import math
import re

from baton import __version__
from baton.app import (
    doctor_entry,
    metadata_entry,
    probe_entry,
    providers_list_entry,
    run_entry,
    sync_entry,
)

CONVERSATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _conversation_value(value: str) -> str:
    """Conversation value."""
    if not CONVERSATION_PATTERN.match(value):
        raise argparse.ArgumentTypeError(
            f"invalid conversation slot: {value!r} (must match "
            f"{CONVERSATION_PATTERN.pattern}, main means the main slot)"
        )
    return value


def _timeout_seconds_value(value: str) -> float:
    """Timeout seconds value."""
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1.0
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError(
            f"invalid timeout value: {value!r} (must be a positive number of seconds)"
        )
    return seconds


def _bool_value(value: str) -> bool:
    """Bool value."""
    lowered = value.strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(
        f"invalid boolean value: {value!r} (only true / false are accepted)"
    )


class NoRepeatAction(argparse.Action):
    """No Repeat Action."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"{option_string} may only appear once")
        setattr(namespace, self.dest, values)


COMMANDS: list[tuple[str, str]] = [
    ("run", "main entry: an internal process the server spawns per turn"),
    ("probe", "debug entry: run one turn locally without a server"),
    ("providers", "show the built-in catalog and local availability"),
    ("doctor", "self check: server reachability / install status / log directory writability"),
    (
        "metadata",
        "capability probe: list the provider's models / agents / skills / "
        "commands / thought_levels",
    ),
    (
        "sync",
        "extension config sync: read a manifest and write each provider's "
        "native config files per the layout table (no server)",
    ),
]


_NOT_IMPLEMENTED: set[str] = set()


def _cmd_not_implemented(args: argparse.Namespace) -> int:
    """Cmd not implemented."""
    print(f"baton {args.command} is not implemented yet and will arrive in a later stage.")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """Build parser."""
    parser = argparse.ArgumentParser(
        prog="baton",
        description="agent wrapper: connects to various agents, normalizes "
        "their output, and reports it to the local server.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"baton {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in COMMANDS:
        if name == "run":
            sub = subparsers.add_parser(name, help=help_text)

            sub.add_argument("--provider", required=True, help="built-in catalog entry name")
            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument(
                "--workdir",
                required=True,
                help="working directory for the agent session (required)",
            )
            sub.add_argument(
                "--server-url",
                default=None,
                help="server address (can also come from BATON_SERVER_URL)",
            )
            sub.add_argument(
                "--agent",
                default=None,
                help="switch to this agent (the id of a mode entry in metadata, "
                "optional; omitted = the provider default; an unknown id fails "
                "the startup check with exit code 2)",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="set the reasoning effort level (a value from metadata "
                "thought_levels, optional; omitted = no change; if it cannot be "
                "applied a degraded error event is reported and the turn continues)",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="pick a model (the id of a metadata models entry, in "
                "provider_id/model_id form, optional; omitted = the provider's "
                "default behavior; if it cannot be applied a degraded error "
                "event is reported and the turn continues)",
            )
            sub.add_argument(
                "--conversation",
                default=None,
                action=NoRepeatAction,
                type=_conversation_value,
                help="conversation slot (optional; omitted = the main slot, behavior "
                "stays exactly as before; in orchestration each step gets its own "
                "slot and the same slot reuses the agent session across turns)",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="auto-decline mode switch approval requests (the "
                "ExitPlanMode reverse request; on by default; pass "
                "--decline-mode-switch=false to restore manual approval; "
                "affects zcode and acp providers such as kimi, other "
                "providers ignore it)",
            )
            sub.add_argument(
                "--new-session",
                type=_bool_value,
                default=False,
                help="start a fresh native agent session instead of resuming "
                "the stored binding; the new session id replaces the stored "
                "binding through the normal write-back path (intended for the "
                "one fallback attempt after a startup failure; Issue #289; "
                "off by default, so normal runs still resume the stored "
                "session)",
            )
            sub.add_argument(
                "--first-token-timeout",
                type=_timeout_seconds_value,
                default=None,
                action=NoRepeatAction,
                help="abort the turn when no provider activity arrives within "
                "this many seconds of dispatch (first token timeout; Issue #278; "
                "optional; omitted = no limit)",
            )
            sub.add_argument(
                "--event-gap-timeout",
                type=_timeout_seconds_value,
                default=None,
                action=NoRepeatAction,
                help="abort the turn when no provider activity arrives for this "
                "many seconds after the first event (event gap timeout; Issue "
                "#278; optional; omitted = no limit)",
            )
            sub.set_defaults(func=run_entry)
        elif name == "probe":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument("--provider", required=True, help="built-in catalog entry name")

            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument(
                "--workdir",
                required=True,
                help="working directory for the agent session (required)",
            )

            sub.add_argument("--prompt", required=True, help="the prompt text for this turn")
            sub.add_argument(
                "--fresh",
                action="store_true",
                help="ignore and clear this session's debug cache and start fresh",
            )

            sub.add_argument(
                "--agent",
                default=None,
                help="switch to this agent (same meaning and same errors as run; an "
                "unknown id fails the startup check with exit code 2)",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="set the reasoning effort level (same meaning as run; if it cannot "
                "be applied a degraded error line is printed, the turn continues)",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="pick a model (same meaning as run; if it cannot be applied a "
                "degraded error line is printed, the turn continues)",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="auto-decline mode switch approval requests (same meaning and default as run)",
            )
            sub.set_defaults(func=probe_entry)
        elif name == "providers":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "action",
                nargs="?",
                default="list",
                choices=["list"],
                help="only list is supported for now",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable snapshot (providers[]; used by podium's periodic "
                "probe, Issue #178)",
            )
            sub.set_defaults(func=_cmd_providers_list)
        elif name == "metadata":
            sub = subparsers.add_parser(name, help=help_text)

            sub.add_argument(
                "provider",
                nargs="?",
                default=None,
                help="collect only this provider (default walks all catalog entries)",
            )
            sub.add_argument(
                "--workdir",
                default=None,
                help="collect the capability view under this directory (default is a "
                "neutral directory, global capabilities only)",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable structured output (default is human-readable)",
            )
            sub.set_defaults(func=metadata_entry)
        elif name == "sync":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--manifest",
                required=True,
                help="path to the manifest.json sync material (skills / agents packages "
                "resolve relative to its directory)",
            )
            sub.add_argument(
                "--provider",
                action="append",
                default=None,
                help="limit the sync scope this round (repeatable; default processes "
                "every provider in the manifest)",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="compute all actions but write nothing (result action becomes planned)",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable result (default is human-readable: one line per "
                "provider per target)",
            )
            sub.add_argument(
                "--home",
                default=None,
                help="base directory for expanding ~ in layout table paths (default is "
                "the real $HOME; for tests and isolation)",
            )
            sub.set_defaults(func=sync_entry)
        else:  # doctor
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--server-url",
                default=None,
                help="server address (can also come from BATON_SERVER_URL; the check is "
                "skipped when not configured)",
            )
            sub.set_defaults(func=doctor_entry)
    return parser


def _cmd_providers_list(args: argparse.Namespace) -> int:
    """Cmd providers list."""
    return providers_list_entry(as_json=bool(getattr(args, "json", False)))


def main(argv: list[str] | None = None) -> int:
    """Main."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
