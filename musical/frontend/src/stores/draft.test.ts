

import { beforeEach, describe, expect, it } from "vitest";

import { DRAFT_KEY_BLANK, useDraftStore } from "./draft";

beforeEach(() => {
  useDraftStore.setState({ drafts: {} });
  localStorage.clear();
});

describe("draft store", () => {
  it("get missing return empty draft", () => {
    const draft = useDraftStore.getState().getDraft(DRAFT_KEY_BLANK);
    expect(draft.text).toBe("");
    expect(draft.attachments).toEqual([]);
  });

  it("update only new updatedAt", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "hello" });
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { workdir: "/repo" });
    const draft = useDraftStore.getState().getDraft(DRAFT_KEY_BLANK);
    expect(draft.text).toBe("hello");
    expect(draft.workdir).toBe("/repo");
  });

  it("keeps drafts independent between tabs", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    useDraftStore.getState().updateDraft("cs_x", { text: "B" });
    expect(useDraftStore.getState().getDraft(DRAFT_KEY_BLANK).text).toBe("A");
    expect(useDraftStore.getState().getDraft("cs_x").text).toBe("B");
  });

  it("clear draft", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    useDraftStore.getState().clearDraft(DRAFT_KEY_BLANK);
    expect(useDraftStore.getState().getDraft(DRAFT_KEY_BLANK).text).toBe("");
  });

  it("(§3.3-③ with)", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    expect(localStorage.length).toBe(0);
  });
});
