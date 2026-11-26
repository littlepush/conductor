





import type { SkinColors } from "./api/customSkins";

const DRAFT_KEY = "conductor.skin.importDraft";

export interface SkinImportDraft {
  name: string;
  base_skin: string | null;
  colors: SkinColors;
}


export function stashImportDraft(draft: SkinImportDraft): void {
  try {
    sessionStorage.setItem(DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // Import drafts are optional when session storage is unavailable.
  }
}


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
