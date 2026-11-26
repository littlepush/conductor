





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

describe("MsgUser attachment ()", () => {
  it("isImageAttachment:png/jpg/webp hazel,txt/pdf pond;attachmentName get last one section", () => {
    expect(isImageAttachment("file:///up/sessions/cs_1/shot.png")).toBe(true);
    expect(isImageAttachment("file:///up/sessions/cs_1/IMG.JPG")).toBe(true);
    expect(isImageAttachment("file:///up/sessions/cs_1/notes.txt")).toBe(false);
    expect(isImageAttachment("file:///up/sessions/cs_1/spec.pdf")).toBe(false);
    expect(attachmentName("file:///up/sessions/cs_1/shot.png")).toBe("shot.png");
  });

  it("button, after open drawer (attachment target)", async () => {
    const { container } = renderMsg(["file:///up/sessions/cs_1/shot.png", "file:///up/sessions/cs_1/notes.txt"]);
    const thumb = await screen.findByRole("button", { name: /shot\.png/ });

    await waitFor(() => expect(container.querySelector("img")).not.toBeNull());
    expect(getAttachmentBlob).toHaveBeenCalledWith(expect.objectContaining({ id: "srv_a" }), "cs_1", "shot.png");
    fireEvent.click(thumb);
    expect(openFile).toHaveBeenCalledWith({
      kind: "attachment",
      serverId: "srv_a",
      sessionId: "cs_1",
      name: "shot.png",
    });

    expect(container.querySelector('[class*="attachChip"]')?.textContent).toContain("notes.txt");
    expect(screen.queryByRole("button", { name: /notes\.txt/ })).toBeNull();
  });

  it("only with chip, request", () => {
    renderMsg(["file:///up/sessions/cs_1/notes.txt"]);
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("notes.txt")).toBeTruthy();
    expect(getAttachmentBlob).not.toHaveBeenCalled();
  });
});
