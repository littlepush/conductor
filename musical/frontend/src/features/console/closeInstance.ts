// 统一关闭动作（会话页多实例正式方案 §4.3 关闭动作层）：侧栏 × 关闭页签与
// 服务器删除共用的清理入口。清理分两层——组件卸载层（WS 退订 + resetSession，
// 挂在实例组件卸载副作用里无差别执行）不在本文件；本函数只做关闭动作层：
// 清草稿、抽屉归属清理、卸载注册表条目、决定下一激活目标并导航。
// LRU 淘汰不走这里（草稿保留），只由路由同步处做 evict + 抽屉归属清理。
//
// 去向（决策 D1，页签式语义）：关的是当前路由指向的实例 → 激活最近使用的
// 剩余实例（nextActivate），全部关完才回空白草稿页（#/）；关的不是当前实例
// → 路由不动。

import { useDraftStore } from "../../stores/draft";
import { useFileViewerStore } from "../../stores/fileViewer";
import { useOpenedSessionsStore } from "../../stores/openedSessions";
import { useServersStore } from "../../stores/servers";
import { useSessionInstancesStore, type SessionInstanceRef } from "../../stores/sessionInstances";
import { useTerminalSessionsStore } from "../../stores/terminalSessions";

/**
 * 导航出口：只发会话路径字符串。react-router 的 navigate 参数面更宽
 * （兼容本类型），测试里直接喂 spy。
 */
export type CloseNavigate = (to: string) => void;

/** 当前路由指向的实例（由调用方从路由解析；不在会话页时为 null）。 */
export interface CurrentInstanceRef {
  serverId: string;
  sessionId: string;
}

/** 从路由位置解析当前实例；不在会话页（空白草稿等）返回 null。 */
export function currentInstanceFromLocation(location: {
  pathname: string;
  search: string;
}): CurrentInstanceRef | null {
  const match = /^\/session\/([^/]+)$/.exec(location.pathname);
  if (!match) {
    return null;
  }
  const serverId =
    new URLSearchParams(location.search).get("server") ?? useServersStore.getState().activeServerId;
  return serverId ? { serverId, sessionId: decodeURIComponent(match[1]) } : null;
}

/** 清草稿 + 抽屉归属清理 + 出注册表（组件卸载层的退订 / 清数据由卸载副作用执行）。 */
function purgeInstance(ref: SessionInstanceRef): void {
  useDraftStore.getState().clearDraft(ref.sessionId);
  // 抽屉全局单份：展示的文件归属于该实例才关闭（对照其他会话看文件时不动）
  const target = useFileViewerStore.getState().target;
  if (target && target.serverId === ref.serverId && target.sessionId === ref.sessionId) {
    useFileViewerStore.getState().close();
  }
  useSessionInstancesStore.getState().evict(ref);
  // 走查批 G3：× = 从「已打开列表」移除（本地立即消失并异步同步到服务端；
  // 服务端会话保留）
  useOpenedSessionsStore.getState().remove(ref.serverId, ref.sessionId);
}

function navigateToNext(excluding: SessionInstanceRef, navigate: CloseNavigate): void {
  const next = useSessionInstancesStore.getState().nextActivate(excluding);
  if (next) {
    navigate(`/session/${encodeURIComponent(next.sessionId)}?server=${next.serverId}`);
  } else {
    navigate("/");
  }
}

/** 侧栏 × 关闭页签（D1：关当前 → 最近使用的剩余实例，无则空白草稿页；非当前 → 路由不动）。 */
export function closeInstance(
  ref: SessionInstanceRef,
  current: CurrentInstanceRef | null,
  navigate: CloseNavigate,
): void {
  const wasCurrent =
    current !== null && current.serverId === ref.serverId && current.sessionId === ref.sessionId;
  purgeInstance(ref);
  if (wasCurrent) {
    navigateToNext(ref, navigate);
  }
}

/**
 * 服务器删除（方案 §4.3 规则表「服务器删除」行）：该服务器全部实例卸载
 * （清草稿、抽屉归属清理、退订与清数据走各实例卸载副作用）；激活实例在
 * 其中时导航到剩余最近使用实例，无则空白草稿页。
 * 终端挂断并在此处（方案阶段 3 WBS「服务器删除挂断终端」）：保活表移除
 * 该服务器，终端体随之卸载、关 WS（服务端回收 PTY 子进程）。
 */
export function closeServerInstances(
  serverId: string,
  current: CurrentInstanceRef | null,
  navigate: CloseNavigate,
): void {
  // 先挂断终端：保活表缩编触发终端体卸载（实例卸载副作用在 React 渲染后
  // 才跑，顺序无关；这里先清表，面板立刻不再显示该服务器的终端）
  useTerminalSessionsStore.getState().hangupServer(serverId);
  // 走查批 G3：该服务器「已打开清单」条目全部移除（含未挂载的登记）
  useOpenedSessionsStore.getState().removeServer(serverId);
  const instances = useSessionInstancesStore
    .getState()
    .instances.filter((item) => item.serverId === serverId);
  for (const ref of instances) {
    purgeInstance(ref);
  }
  // 当前路由指向被删服务器的会话（实例可能未挂载，如离线直达）→ 必须离开该路由
  if (current && current.serverId === serverId) {
    const last = instances[instances.length - 1] ?? null;
    // 该服务器实例已全部出表：nextActivate 排除最后一项等价于排除全部
    if (last) {
      navigateToNext(last, navigate);
    } else {
      navigate("/");
    }
  }
}
