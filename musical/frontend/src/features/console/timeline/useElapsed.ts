// elapsed 时钟：running / waiting 条目的耗时会走动。
// 订阅 store 时钟（nowOverride 冻结时钟优先）；active 时挂 1s 定时器推动 clock，
// 只有订阅了时钟的组件（正在走的耗时行）每秒重渲染。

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
