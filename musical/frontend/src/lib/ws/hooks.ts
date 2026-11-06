// 连接状态消费侧 hook：把 WS 断线转成页面 UI 提示（2026-11-06 用户反馈：
// 断开要有明确提示，不能静默）。状态源是 client.ts 的按服务器广播注册表
//（onConnectionState / lastConnectionState）——同一服务器的连接被多个会话
// 实例共享，订阅 options 的回调只有建连者拿得到，页面统一走这里。

import { useSyncExternalStore } from "react";

import { lastConnectionState, onConnectionState } from "./client";

/**
 * 当前服务器的 WS 数据通道是否处于断线中（closed，含等待重连 / 重连握手期）。
 * 重连成功（open）自动复位；首次建连的 connecting 不算断线，不闪提示。
 * 快照取最近一次已知状态：组件挂载前已发生的断线同样带上提示，服务器切换
 * 即时跟随，不需要 effect 里的状态同步。
 */
export function useConnectionOffline(serverId: string): boolean {
  const offline = useSyncExternalStore(
    (onChange) => onConnectionState(serverId, () => onChange()),
    () => lastConnectionState(serverId) === "closed",
  );
  return offline;
}
