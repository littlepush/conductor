// MsgUser 附件渲染测试（2026-11-04 用户反馈：消息里的图片附件要能点开预览）：
// - 图片附件（按扩展名识别）渲染为可点击缩略图，点击打开文件查看抽屉
//   （attachment 目标，字节走 attachments 端点）；
// - 非图片附件维持 📎 chip（不可点）；
// - isImageAttachment / attachmentName 纯函数口径。

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

const getAttachmentBlob = vi.hoisted(() => vi.fn());
const openFile = vi.hoisted(() => vi.fn());

vi.mock("../../../lib/api/uploads", () => ({
  getAttachmentBlob: (...args: unknown[]) => getAttachmentBlob(...args),
}));

vi.mock("../../../stores/fileViewer", () => ({
  useFileViewerStore: (selector: (s: { open: typeof openFile }) => unknown) =>
    selector({ open: openFile }),
}));

import type { MessageItem } from "../../../lib/api/types";
import { attachmentName, isImageAttachment, MsgUser } from "./MsgUser";

vi.mock("../../../stores/servers", () => ({
  useServersStore: (selector: (s: { servers: unknown[] }) => unknown) =>
    selector({ servers: [{ id: "srv_a", name: "alpha" }] }),
}));

function makeMessage(uris: string[]): MessageItem {
  return {
    message_id: "m_1",
    role: "user",
    subagent: null,
    origin: "podium",
    content: uris.map((uri) => ({ type: "resource_link", uri })),
    text: "",
    synthetic_message_id: false,
    started_at: "2026-11-04T10:00:00",
    ended_at: "2026-11-04T10:00:00",
  } as MessageItem;
}

function renderMsg(uris: string[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MsgUser message={makeMessage(uris)} serverId="srv_a" sessionId="cs_1" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  getAttachmentBlob.mockReset().mockResolvedValue(new Blob([new Uint8Array([1])], { type: "image/png" }));
  openFile.mockReset();
});

describe("MsgUser 附件（图片缩略图可点开预览）", () => {
  it("isImageAttachment：png/jpg/webp 是图片，txt/pdf 不算；attachmentName 取最后一段", () => {
    expect(isImageAttachment("file:///up/sessions/cs_1/shot.png")).toBe(true);
    expect(isImageAttachment("file:///up/sessions/cs_1/IMG.JPG")).toBe(true);
    expect(isImageAttachment("file:///up/sessions/cs_1/notes.txt")).toBe(false);
    expect(isImageAttachment("file:///up/sessions/cs_1/spec.pdf")).toBe(false);
    expect(attachmentName("file:///up/sessions/cs_1/shot.png")).toBe("shot.png");
  });

  it("图片附件渲染缩略图按钮，字节到达后可点击并打开抽屉（attachment 目标）", async () => {
    const { container } = renderMsg(["file:///up/sessions/cs_1/shot.png", "file:///up/sessions/cs_1/notes.txt"]);
    const thumb = await screen.findByRole("button", { name: /shot\.png/ });
    // 字节到达后缩略图内是 <img>
    await waitFor(() => expect(container.querySelector("img")).not.toBeNull());
    expect(getAttachmentBlob).toHaveBeenCalledWith(expect.objectContaining({ id: "srv_a" }), "cs_1", "shot.png");
    fireEvent.click(thumb);
    expect(openFile).toHaveBeenCalledWith({
      kind: "attachment",
      serverId: "srv_a",
      sessionId: "cs_1",
      name: "shot.png",
    });
    // 图片不渲染 chip；非图片附件仍是 chip
    expect(container.querySelector('[class*="attachChip"]')?.textContent).toContain("notes.txt");
    expect(screen.queryByRole("button", { name: /notes\.txt/ })).toBeNull();
  });

  it("非图片附件只有 chip，不发起附件字节请求", () => {
    renderMsg(["file:///up/sessions/cs_1/notes.txt"]);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("notes.txt")).toBeTruthy();
    expect(getAttachmentBlob).not.toHaveBeenCalled();
  });
});
