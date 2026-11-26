





import { get } from "./request";
import type { ServerEntry } from "./types";


export interface LastSelected {
  provider: string | null;
  agent: string | null;
  thought_level: string | null;
  model: string | null;

  template: string | null;

  updated_at: string | null;
}


export function getLastSelected(server: ServerEntry): Promise<LastSelected> {
  return get<LastSelected>(server, "/api/last-selected");
}
