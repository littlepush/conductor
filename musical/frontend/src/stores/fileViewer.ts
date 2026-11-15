// 文件查看抽屉的全局开关（S2.6 / S2.8，navigation.md「S2 消息区与右侧面板」：
// 文件路径链接 / artifact 行 / FILES 行 → 顶层右抽屉）。
// 只放「打开目标」这一份真相：抽屉组件按目标自行取数（fs 接口或 artifact 内容），
// 入口组件（时间线 / 右栏）不用关心抽屉内部状态。

import { create } from "zustand";

import { splitViewerRoot } from "../lib/filePaths";

/** 编辑类 tool_call 携带的 before/after diff（tool content 文本）。 */
export interface FileViewerDiff {
  toolCallId: string;
  /** 统一 diff 文本（+/- 行）；write_file 全文写入时 = 新文件全文 */
  text: string;
}

/** 从会话 workdir 内路径打开（fs 接口取数）。path = 相对根目录的 posix 路径。
 *  sessionId 为 null = 无会话取数形态，按 workdir 走服务器级 /api/fs/browse
 *  与 /api/fs/content 取数（api.md §13.6）：空白草稿态（尚无会话），或
 *  workdir 外文件（Issue #232，浏览根 = 文件所在目录），浏览能力不变。 */
export interface PathTarget {
  kind: "path";
  serverId: string;
  sessionId: string | null;
  /** 相对根目录路径（根为 ""） */
  path: string;
  /** 浏览根：会话 workdir 内文件 = 会话 workdir；根外文件 = 所在目录（chip 展示同源） */
  workdir: string;
  /** 编辑类 tool_call 进入时携带的 diff；普通入口为 null（DIFF 页签禁用） */
  diff: FileViewerDiff | null;
}

/** 从 artifact 行打开（内容已随列表在手，不走 fs 接口；navigation.md：
 *  GET …/artifacts/{name}，步骤间数据缓存——内容已在时间线 store 里）。 */
export interface ArtifactTarget {
  kind: "artifact";
  serverId: string;
  sessionId: string;
  name: string;
  content: string;
  workdir: string;
}

/** 从消息区的图片附件缩略图打开（2026-11-04 用户反馈）：name = 发布改写后
 *  resource_link uri 的最后一段；字节走 GET …/attachments/{name} 取回，
 *  抽屉按 blob objectURL 渲染图片。 */
export interface AttachmentTarget {
  kind: "attachment";
  serverId: string;
  sessionId: string;
  name: string;
}

export type FileViewerTarget = PathTarget | ArtifactTarget | AttachmentTarget;

/** 绝对路径（或 `~` 写法）→ PathTarget（Issue #232 三个入口共用：tool 行 /
 *  FILES 行 / 消息正文 Markdown 链接）。workdir 内 = 会话相对路径；workdir 外
 *  = 无会话取数形态（sessionId=null，浏览根 = 文件所在目录，取数走 api.md
 *  §13.6 workdir 级端点；`~` 写法的目录部分原样传递，服务端 expanduser 展开）。 */
export function makePathTarget(
  absolutePath: string,
  workdir: string,
  base: { serverId: string; sessionId: string | null },
  diff: FileViewerDiff | null = null,
): PathTarget {
  const { inside, root, rel } = splitViewerRoot(absolutePath, workdir);
  return {
    kind: "path",
    serverId: base.serverId,
    sessionId: inside ? base.sessionId : null,
    path: rel,
    workdir: inside ? workdir : root,
    diff,
  };
}

interface FileViewerState {
  target: FileViewerTarget | null;
  open: (target: FileViewerTarget) => void;
  close: () => void;
}

export const useFileViewerStore = create<FileViewerState>((set) => ({
  target: null,
  open: (target) => set({ target }),
  close: () => set({ target: null }),
}));
