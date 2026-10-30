"""The shared constants for the active WebSocket close at shutdown.

ws_client / internal/baton_ws / terminal each keep a registry of their active
connections and close them all on shutdown; the close code, the close reason,
and the per-connection cap are the same everywhere, so they are defined once
here instead of being duplicated per module.
"""

from __future__ import annotations

# The WS close code of the shutdown active close (1001 = Going Away, RFC 6455)
WS_CLOSE_CODE = 1001
# A human-readable close reason sent along with the close frame
WS_CLOSE_REASON = "server shutting down"
# The per-connection cap of one active close (seconds): a slow client that
# does not read can hold the close frame in the TCP write buffer and must not
# stall the whole shutdown round
WS_CLOSE_TIMEOUT_SECONDS = 3.0
