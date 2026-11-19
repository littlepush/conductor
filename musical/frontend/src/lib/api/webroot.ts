// The webroot settings endpoints (api.md §12.5, work item #271): GET / PUT
// /api/settings/webroot. The serving podium keeps the current static
// directory (path) and the startup directory (startup_path) in memory: PUT
// validates the directory at the write entrance (a 400 leaves the current
// value unchanged), and a restart serves the startup configuration again.
// Only the Settings -> Debug page uses these.

import { get, send } from "./request";
import type { ServerEntry, WebrootSettings } from "./types";

/** GET /api/settings/webroot: the current directory and the startup directory. */
export function getWebroot(server: ServerEntry): Promise<WebrootSettings> {
  return get<WebrootSettings>(server, "/api/settings/webroot");
}

/** PUT /api/settings/webroot: replace the current directory (validated on the server; a 400 keeps the current value). */
export function putWebroot(server: ServerEntry, path: string): Promise<WebrootSettings> {
  return send<WebrootSettings>(server, "PUT", "/api/settings/webroot", { path });
}
