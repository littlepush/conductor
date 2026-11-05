// session_title 帧的本地缓存补丁：agent 侧标题更新到达时即时改写列表与详情
// 缓存，不等 2s 节流的列表失效刷新（侧栏条目与会话头当场换字，无感知延迟）。

import type { QueryClient } from "@tanstack/react-query";

import type { Paged, SessionDetail, SessionItem } from "./api/types";

/**
 * 把新标题写进 [serverId, "sessions"] 列表缓存与详情缓存（命中条目替换，
 * 未命中不动——缓存不在时靠既有轮询 / 失效刷新兜底）。帧只在标题实际变更
 * 时发（服务端守卫），这里不做二次校验。
 */
export function patchSessionTitle(
  queryClient: QueryClient,
  serverId: string,
  sessionId: string,
  title: string,
): void {
  queryClient.setQueryData<Paged<SessionItem>>([serverId, "sessions"], (paged) =>
    paged
      ? {
          ...paged,
          items: paged.items.map((item) =>
            item.session_id === sessionId ? { ...item, title } : item,
          ),
        }
      : paged,
  );
  queryClient.setQueryData<SessionDetail>([serverId, "sessions", sessionId], (detail) =>
    detail && detail.session_id === sessionId ? { ...detail, title } : detail,
  );
}
