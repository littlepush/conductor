import { Chip } from "../../components/Chip";
import type { ServerEntry } from "../../lib/api/types";
import type { ServerHealth } from "./hooks";
import styles from "./ServerChips.module.css";

// S3.4 / S3.5 顶部的服务器 chips：清单来自浏览器本地（S3.1 管理），
// 选中项 = 当前服务器（点击切换当前服务器，页面数据随 queryKey 换源）；
// 探活失败的服务器标 offline（仍可点，数据区会显示离线提示）。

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
