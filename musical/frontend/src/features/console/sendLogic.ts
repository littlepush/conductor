




import type { MetadataAgentEntry, MetadataProviderEntry, PromptBlock, Template, TurnParams } from "../../lib/api/types";
import type { LastSelected } from "../../lib/api/lastSelected";
import { buildPrimaryAgentOptions, primaryAgentEntries } from "../../lib/providerOptions";
import { DRAFT_KEY_BLANK, type Draft } from "../../stores/draft";


export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;


const PASTE_MIME_TO_EXT: Record<string, string> = {
  "image/png": "png",
  "image/jpeg": "jpg",
  "image/gif": "gif",
  "image/webp": "webp",
  "text/plain": "txt",
  "application/pdf": "pdf",
};






export function ensurePastedFileName(file: File, index: number): File {
  if (file.name && file.name.trim() !== "") {
    return file;
  }
  const ext = PASTE_MIME_TO_EXT[file.type] ?? "bin";
  const name = `pasted-${index + 1}.${ext}`;
  try {
    return new File([file], name, { type: file.type, lastModified: file.lastModified });
  } catch {

    return file;
  }
}


export const SELECT_NONE_OPTION = "__none__";


export function uploadLimitMessage(fileName: string): string {
  return `${fileName} exceeds the 50 MiB limit`;
}


export function findOversizedFiles(files: File[]): string[] {
  return files.filter((file) => file.size > MAX_UPLOAD_BYTES).map((file) => file.name);
}







export function shouldClearDraftEntirely(hasSession: boolean): boolean {
  return !hasSession;
}






export function isBlankDraftVisible(draft: Draft): boolean {
  return draft.workdir.trim() !== "" || draft.text.trim() !== "" || draft.attachments.length > 0;
}








export function buildTurnParams(draft: Draft): TurnParams | null {
  const text = draft.text.trim();
  if (!text && draft.attachments.length === 0) {
    return null;
  }
  const prompt: PromptBlock[] = [
    ...draft.attachments.map(
      (item) => ({ type: "resource_link", uri: item.uri, name: item.name }) as PromptBlock,
    ),
    ...(text ? [{ type: "text", text } as PromptBlock] : []),
  ];
  const params: TurnParams = { prompt };
  if (draft.provider && !draft.template) {
    params.provider = draft.provider;
  }
  if (draft.workdir.trim()) {
    params.workdir = draft.workdir.trim();
  }
  if (draft.agent && !draft.template) {
    params.agent = draft.agent;
  }
  if (draft.thoughtLevel && !draft.template) {
    params.thought_level = draft.thoughtLevel;
  }


  if (draft.model && !draft.template) {
    params.model = draft.model;
  }
  if (draft.template) {
    params.conductor_template = draft.template;
    params.auto_choose_enabled = draft.autoChooseEnabled;
  }
  return params;
}


export type LastSelectedDraft = Pick<Draft, "provider" | "agent" | "thoughtLevel" | "model" | "template">;















export function sanitizeLastSelected(
  memory: LastSelected,
  providers: MetadataProviderEntry[],
  templates: Template[],
): LastSelectedDraft {
  const template =
    memory.template !== null && templates.some((item) => item.name === memory.template)
      ? memory.template
      : null;
  const entry = providers.find((item) => item.provider === memory.provider) ?? null;
  const provider = memory.provider !== null && entry !== null ? memory.provider : null;
  const agents = entry?.agents ?? [];
  const thoughtLevels = entry?.thought_levels ?? [];
  const models = entry?.models ?? [];
  return {
    provider,
    agent:
      provider !== null && memory.agent !== null && primaryAgentEntries(agents).some((item) => item.id === memory.agent)
        ? memory.agent
        : null,
    thoughtLevel:
      provider !== null && memory.thought_level !== null && thoughtLevels.some((item) => item.value === memory.thought_level)
        ? memory.thought_level
        : null,
    model:
      provider !== null && memory.model !== null && models.some((item) => item.id === memory.model)
        ? memory.model
        : null,
    template,
  };
}


export function isDraftSelectsEmpty(draft: Draft): boolean {
  return (
    draft.provider === null &&
    draft.agent === null &&
    draft.thoughtLevel === null &&
    draft.template === null &&
    draft.model === null
  );
}







export function shouldBackfillLastSelected(draftKey: string, draft: Draft): boolean {
  return draftKey === DRAFT_KEY_BLANK && isDraftSelectsEmpty(draft);
}







export function lastSelectedFromDraft(draft: Draft): LastSelected {
  return {
    provider: draft.provider,
    agent: draft.agent,
    thought_level: draft.thoughtLevel,
    model: draft.template ? null : draft.model,
    template: draft.template,
    updated_at: new Date().toISOString(),
  };
}






export function findProviderAutoEntry(entries: MetadataAgentEntry[]): MetadataAgentEntry | null {
  const primary = primaryAgentEntries(entries);
  return (
    primary.find((a) => a.id.toLowerCase() === "auto" || a.name.toLowerCase() === "auto") ?? null
  );
}







export function buildAgentOptions(
  entries: MetadataAgentEntry[],
): { value: string; label: string }[] {
  const autoEntry = findProviderAutoEntry(entries);
  const head = autoEntry ? [] : [{ value: SELECT_NONE_OPTION, label: "auto" }];
  return head.concat(buildPrimaryAgentOptions(entries));
}










export function agentSelectValue(entries: MetadataAgentEntry[], draftAgent: string | null): string {
  if (draftAgent !== null) {
    return draftAgent;
  }
  return findProviderAutoEntry(entries)?.id ?? SELECT_NONE_OPTION;
}









export function selectDisabled(
  field: "provider" | "agent" | "thought" | "model",
  draft: Draft,
): boolean {
  const templateLocked = draft.template !== null;
  if (field === "provider") {
    return templateLocked;
  }
  return templateLocked || draft.provider === null;
}



export type SendButtonState = "disabled" | "send" | "stop" | "queue" | "submit";







export function sendButtonState(hasRunningTurn: boolean, hasInput: boolean): SendButtonState {
  if (hasRunningTurn) {
    return hasInput ? "queue" : "stop";
  }
  return hasInput ? "send" : "disabled";
}







export function takeoverButtonState(hasText: boolean): SendButtonState {
  return hasText ? "submit" : "disabled";
}
