// 导入草稿的交接站（musical Issue #123 方案 §4.5.3）：外观页 Import 卡解析
// 文件成功后，把解析结果暂存这里并跳编辑器「新建」——编辑器挂载时取走并
// 预填表单，用户确认 / 调整后 SAVE 才真正 POST 落库。暂存走 sessionStorage
// （readJson / writeJson 走 localStorage，这里不用它们）：按标签页隔离、跨
// 路由跳转不丢，取走即清（一次性），标签页关闭后残留草稿自然作废。

import type { SkinColors } from "./api/customSkins";

const DRAFT_KEY = "conductor.skin.importDraft";

export interface SkinImportDraft {
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}

/** 暂存导入草稿（下一次进入编辑器新建模式时取走）。 */
export function stashImportDraft(draft: SkinImportDraft): void {
  try {
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // sessionStorage 不可用（隐私模式等）：草稿落不了盘，导入退化为
    // 「进了编辑器但没预填」，用户手动重填，不阻断流程
  }
}

/** 取走导入草稿（读后即清；无草稿 / 解析失败 / 形态不符返回 null）。 */
export function takeImportDraft(): SkinImportDraft | null {
  let draft: SkinImportDraft | null = null;
  try {
    const raw = sessionStorage.getItem(DRAFT_KEY);
    sessionStorage.removeItem(DRAFT_KEY);
    draft = raw === null ? null : (JSON.parse(raw) as SkinImportDraft);
  } catch {
    return null;
  }
  if (draft === null || typeof draft !== "object" || typeof draft.colors !== "object" || draft.colors === null) {
    return null;
  }
  return draft;
}
