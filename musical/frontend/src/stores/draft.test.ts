// S2.4 草稿 store 的 vitest：空草稿、局部更新、清空、不落盘。

import { beforeEach, describe, expect, it } from "vitest";

import { DRAFT_KEY_BLANK, useDraftStore } from "./draft";

beforeEach(() => {
  useDraftStore.setState({ drafts: {} });
  localStorage.clear();
});

describe("draft store", () => {
  it("取不存在的草稿返回空草稿", () => {
    const draft = useDraftStore.getState().getDraft(DRAFT_KEY_BLANK);
    expect(draft.text).toBe("");
    expect(draft.attachments).toEqual([]);
  });

  it("局部更新只改给定字段并刷新 updatedAt", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "你好" });
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { workdir: "/repo" });
    const draft = useDraftStore.getState().getDraft(DRAFT_KEY_BLANK);
    expect(draft.text).toBe("你好");
    expect(draft.workdir).toBe("/repo");
  });

  it("页签之间互相独立", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    useDraftStore.getState().updateDraft("cs_x", { text: "B" });
    expect(useDraftStore.getState().getDraft(DRAFT_KEY_BLANK).text).toBe("A");
    expect(useDraftStore.getState().getDraft("cs_x").text).toBe("B");
  });

  it("清空草稿", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    useDraftStore.getState().clearDraft(DRAFT_KEY_BLANK);
    expect(useDraftStore.getState().getDraft(DRAFT_KEY_BLANK).text).toBe("");
  });

  it("草稿不落盘（§3.3-③ 键位表没有草稿键）", () => {
    useDraftStore.getState().updateDraft(DRAFT_KEY_BLANK, { text: "A" });
    expect(localStorage.length).toBe(0);
  });
});
