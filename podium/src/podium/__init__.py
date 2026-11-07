"""podium — the local server of conductor (the podium).

Downward, it hosts baton subprocesses per the frozen protocol
(baton/docs/report-protocol-v1.md) — one process per turn; upward, it provides
HTTP + WebSocket interfaces to the web UI / mobile clients / the orchestration
layer (session management / task publishing / real-time subscription / history
queries).
"""

__version__ = "0.5.17"
