// api.md §4.7 新建会话的上次选择记忆（2026-11-07 用户口径）：创建会话成功后
// podium 自动把本次的五个选择值（provider / agent / thought_level / model /
// conductor_template）记入服务端 last_selected 表，任何浏览器连到同一台
// 服务器读到同一份记忆。前端只在空白草稿页签（五选择框全空）读取并回填，
// 没有写接口——记录完全由创建会话动作触发。

import { get } from "./request";
import type { ServerEntry } from "./types";

/** GET /api/last-selected 响应（api.md §4.7；从未记录过则六个字段全为 null）。 */
export interface LastSelected {
  provider: string | null;
  agent: string | null;
  thought_level: string | null;
  model: string | null;
  /** 编排模板名（创建请求参数 conductor_template 的记录形态，与界面用词一致） */
  template: string | null;
  /** 最近一次记录时刻（ISO 8601 UTC 毫秒）；无记忆为 null */
  updated_at: string | null;
}

/** GET /api/last-selected：最近一次创建会话携带的五个选择值。 */
export function getLastSelected(server: ServerEntry): Promise<LastSelected> {
  return get<LastSelected>(server, "/api/last-selected");
}
