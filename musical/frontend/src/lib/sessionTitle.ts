


import type { QueryClient } from "@tanstack/react-query";

import type { Paged, SessionDetail, SessionItem } from "./api/types";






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
