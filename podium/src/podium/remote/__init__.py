"""podium's optional conductor-service integration (work item 288, design doc §6-§7).

The package owns everything the "remote access" feature needs on the podium
side:

- `settings` — the persisted remote configuration (`remote.json`, no tokens);
- `credentials` — PAT, reverse-token, and registration-key storage;
- `protocol` — the binary frame codec of the `/connect/v1` tunnel;
- `connector` — the outbound tunnel session with reconnect and the HTTP /
  WebSocket forwarding toward the local podium server;
- `manager` — account login, remote registration, logout, connection lifecycle,
  and the status snapshot served by the local management API;
- `api` — the loopback-only management endpoints under `/api/conductor/*`.

The feature is strictly optional: with `remote_enabled=false` (the default)
podium runs exactly like before and nothing in this package starts.
"""

from podium.remote.manager import RemoteManager
from podium.remote.settings import RemoteSettings, normalize_conductor_url

__all__ = ["RemoteManager", "RemoteSettings", "normalize_conductor_url"]
