"""The two no-response timers of a provider turn (Issue #278).

A provider can hang silently: the upstream model service takes the request
and never answers, and before this module the adapters simply waited for as
long as the agent process stayed alive (the 2026-11-20 kimi outage waited
9m41s for an upstream error). The two timers bound that wait on baton's side:

- first token: from dispatching the prompt to the first provider activity;
- event gap: between two consecutive provider activities after the first.

The values are computed by the server (podium knows whether the step has
another provider candidate to switch to) and passed at spawn time; when the
spawn omits them both timers stay disabled and behavior is unchanged.

While a human request is pending (the agent is suspended waiting for a human
answer) the watch is suspended: that wait belongs to the human, not to the
provider. Delivering the decision counts as activity and resumes the watch.
"""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(frozen=True)
class NoResponsePolicy:
    """The timer values of one turn (None = that timer is disabled)."""

    first_token_seconds: float | None = None
    event_gap_seconds: float | None = None

    @property
    def enabled(self) -> bool:
        """True when at least one timer has a value."""
        return self.first_token_seconds is not None or self.event_gap_seconds is not None


class NoResponseTimeout(Exception):
    """A no-response timer fired; the turn ends with the error terminal state."""


class NoResponseWatch:
    """Tracks the two no-response deadlines across one prompt cycle / round.

    One watch per dispatch: multi-cycle turns (followups, async-question
    rounds) create a fresh watch per cycle, so each dispatch gets its own
    first-token window.
    """

    def __init__(self, policy: NoResponsePolicy | None) -> None:
        self._policy = policy
        self._started = time.monotonic()
        self._last_activity = self._started
        self._first_seen = False
        self._suspended = False

    def note_activity(self) -> None:
        """Record provider activity (an update frame, a notice, a decision)."""
        self._last_activity = time.monotonic()
        self._first_seen = True
        self._suspended = False

    def suspend(self) -> None:
        """Pause both timers (a human request is pending)."""
        self._suspended = True

    def expired(self) -> str | None:
        """Return the failure message when a timer fired, else None."""
        policy = self._policy
        if policy is None or self._suspended:
            return None
        now = time.monotonic()
        if not self._first_seen:
            seconds = policy.first_token_seconds
            if seconds is not None and now - self._started > seconds:
                return f"no provider activity within {seconds:g}s of dispatch (first token timeout)"
            return None
        seconds = policy.event_gap_seconds
        if seconds is not None and now - self._last_activity > seconds:
            return f"no provider activity for {seconds:g}s since the last event (event gap timeout)"
        return None

    def seconds_until_expiry(self) -> float | None:
        """Seconds until the earlier armed deadline (None = nothing armed).

        Consumers whose event loop parks on a long wait (cursor parks on the
        whole-turn deadline) cap their wait with this value so the expiry
        check actually runs on time; poll-loop consumers (acp / zcode / codex)
        already re-check every spin and ignore it.
        """
        policy = self._policy
        if policy is None or self._suspended:
            return None
        now = time.monotonic()
        if not self._first_seen:
            if policy.first_token_seconds is None:
                return None
            return self._started + policy.first_token_seconds - now
        if policy.event_gap_seconds is None:
            return None
        return self._last_activity + policy.event_gap_seconds - now
