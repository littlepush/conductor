import { Chip } from "../../components/Chip";
import type { ServerEntry } from "../../lib/api/types";
import type { ServerHealth } from "./hooks";
import styles from "./ServerChips.module.css";





interface ServerChipsProps {
  servers: ServerEntry[];
  health: ServerHealth[];
  activeServerId: string | null;
  onSelect: (id: string) => void;
}

export function ServerChips({ servers, health, activeServerId, onSelect }: ServerChipsProps) {
  return (
    <div className={styles.chips} role="group" aria-label="Servers">
      {servers.map((server, index) => {
        const state = health[index] ?? { kind: "pending" as const };
        const offline = state.kind === "fail";
        return (
          <Chip
            key={server.id}
            label={offline ? `${server.name.toLowerCase()} · offline` : server.name.toLowerCase()}
            selected={server.id === activeServerId}
            dot={state.kind === "ok" ? "ok" : offline ? "err" : "none"}
            onClick={() => onSelect(server.id)}
          />
        );
      })}
    </div>
  );
}
