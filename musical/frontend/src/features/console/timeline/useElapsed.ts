



import { useEffect } from "react";

import { useTimelineStore, timelineNow } from "./store";

export function useElapsed(active: boolean): number {
  const now = useTimelineStore((s) => timelineNow(s));
  useEffect(() => {
    if (!active) {
      return;
    }
    const timer = window.setInterval(() => {
      useTimelineStore.setState({ clock: Date.now() });
    }, 1000);
    return () => window.clearInterval(timer);
  }, [active]);
  return now;
}
