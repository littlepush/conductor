// 文件查看抽屉图片预览测试（2026-11-06 用户反馈：图片文件在抽屉里只能看到
// "binary file — preview unavailable"）：
// - isImageName / mimeForImageName 纯函数口径（与 podium raw 端点白名单一致）；
// - fixture 态：blobs 里的 dataURL 直接渲染 <img>，不发请求；
// - 真实态：content 端点给 binary payload（content=null），raw 端点取回字节，
//   objectURL 渲染；不再出现 binary 不可预览的文案。

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

const toast = vi.hoisted(() => vi.fn());
vi.mock("../../components/toastStore", () => ({ showToast: toast }));

const downloadBlob = vi.hoisted(() => vi.fn());
const downloadWorkdirBlob = vi.hoisted(() => vi.fn());


const readFsRawBlob = vi.hoisted(() => vi.fn());

vi.mock("../../lib/api/fs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api/fs")>();
  return {
    ...actual,
    createFsDownloadUrl: downloadBlob,
    createWorkdirFsDownloadUrl: downloadWorkdirBlob,
    readFsRawBlob: (...args: unknown[]) => readFsRawBlob(...args),
  };
});

vi.mock("../../stores/servers", () => ({
  useServersStore: (selector: (s: { servers: unknown[] }) => unknown) =>
    selector({ servers: [{ id: "srv_a", name: "alpha" }] }),
}));

import type { FileViewerFixtureData } from "../console/consoleFixture";
import type { PathTarget } from "../../stores/fileViewer";
import { isImageName, mimeForImageName } from "../../lib/imageTypes";
import { ApiError } from "../../lib/api/request";
import { DrawerBody } from "./FileViewerDrawer";

// jsdom 缺 ResizeObserver：ScrollViewport 挂载时需要，桩成空实现
vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);

// jsdom 缺 URL.createObjectURL / revokeObjectURL：只补静态方法（不能整类替换，
// undici fetch 内部依赖 URL 构造器）
let objectUrlSeq = 0;
Object.defineProperty(URL, "createObjectURL", {
  value: () => `blob:mock-${(objectUrlSeq += 1)}`,
  configurable: true,
});
Object.defineProperty(URL, "revokeObjectURL", { value: () => undefined, configurable: true });

const PNG_BYTES = new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10]);

function fixtureData(): FileViewerFixtureData {
  return {
    path: "docs/bands.png",
    workdir: "~/Projects/conductor",
    chip: "devbox · ~/Projects/conductor",
    tree: {
      "": {
        path: "",
        parent: null,
        truncated: false,
        entries: [{ name: "docs", type: "dir", size: null, modified_at: "2026-11-06T10:00:00.000Z" }],
      },
      docs: {
        path: "docs",
        parent: "",
        truncated: false,
        entries: [
          { name: "bands.png", type: "file", size: 812, modified_at: "2026-11-06T10:00:00.000Z" },
        ],
      },
    },
    contents: {
      "docs/bands.png": {
        path: "docs/bands.png",
        name: "bands.png",
        size: 812,
        binary: true,
        encoding: null,
        lines: 0,
        truncated: false,
        content: null,
      },
    },
    blobs: { "docs/bands.png": "data:image/png;base64,iVBORw0KGgo=" },
  };
}

function pathTarget(): PathTarget {
  return {
    kind: "path",
    serverId: "srv_a",
    sessionId: "cs_1",
    path: "docs/bands.png",
    workdir: "~/Projects/conductor",
    diff: null,
  };
}

function renderBody(fixtureFs: FileViewerFixtureData | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DrawerBody target={pathTarget()} serverName="alpha" fixtureFs={fixtureFs} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  readFsRawBlob.mockReset().mockResolvedValue(new Blob([PNG_BYTES], { type: "image/png" }));
});

describe("图片类型识别（与 podium raw 端点白名单同口径）", () => {
  it("png/jpg/svg/avif 是图片，txt/py/md 不是；大小写不敏感", () => {
    for (const name of ["a.png", "b.JPG", "c.svg", "d.avif", "shot.jpeg"]) {
      { expect(isImageName(name)).toBe(true); }
    }
    for (const name of ["a.txt", "b.py", "c.md", "noext", ".hidden", "dir/", ""]) {
      { expect(isImageName(name)).toBe(false); }
    }
  });

  it("mimeForImageName 给出与扩展名对应的 MIME", () => {
    expect(mimeForImageName("a.png")).toBe("image/png");
    expect(mimeForImageName("B.JPG")).toBe("image/jpeg");
    expect(mimeForImageName("a.txt")).toBeNull();
  });
});

describe("抽屉图片预览", () => {
  it("fixture 态：blobs 的 dataURL 直接渲染，不发请求、不出 binary 文案", async () => {
    renderBody(fixtureData());
    const img = await screen.findByRole("img");
    expect(img.getAttribute("src")).toBe("data:image/png;base64,iVBORw0KGgo=");
    expect(screen.queryByText(/binary file — preview unavailable/)).toBeNull();
    expect(readFsRawBlob).not.toHaveBeenCalled();
    // meta 行走 IMAGE 口径；页签组不渲染（图片没有 SOURCE / DIFF）
    expect(screen.getByText(/IMAGE · READ-ONLY/)).not.toBeNull();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("真实态：content 给 binary payload，raw 端点取字节渲染 objectURL", async () => {
    const fx = fixtureData();
    renderBody({ ...fx, blobs: undefined });
    await waitFor(() => {
      expect(screen.getByRole("img").getAttribute("src")).toMatch(/^blob:mock-\d+$/);
    });
    expect(readFsRawBlob).toHaveBeenCalledWith(
      expect.objectContaining({ id: "srv_a" }),
      "cs_1",
      "docs/bands.png",
    );
    expect(screen.queryByText(/binary file — preview unavailable/)).toBeNull();
  });

  it("raw 取数失败：给出错误文案而不是白屏", async () => {
    readFsRawBlob.mockRejectedValue(new Error("boom"));
    const fx = fixtureData();
    renderBody({ ...fx, blobs: undefined });
    await waitFor(() => {
      expect(screen.getByText(/failed to load|boom/)).not.toBeNull();
    });
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("点击下载：图片从渲染源取字节触发下载（不依赖 content 文本）", async () => {
    const fx = fixtureData();
    renderBody(fx);
    await screen.findByRole("img");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    fireEvent.click(screen.getByLabelText("Download file"));
    await waitFor(() => {
      expect(click).toHaveBeenCalled();
    });
    click.mockRestore();
  });
});


describe("Original file download", () => {
  it.each(["cs_1", null])("downloads binary files in scope %s", async (sessionId) => {
    const url = "https://files.example/api/fs/download-file?ticket=short-lived";
    downloadBlob.mockResolvedValue(url);
    downloadWorkdirBlob.mockResolvedValue(url);
    const fx = fixtureData();
    const path = "archive.zip";
    fx.contents[path] = { ...fx.contents["docs/bands.png"], name: path, path };
    const client = new QueryClient();
    render(<QueryClientProvider client={client}><DrawerBody target={{ ...pathTarget(), sessionId, path }} serverName="alpha" fixtureFs={fx} /></QueryClientProvider>);
    await screen.findByText(/binary file/);
    const save = vi.spyOn(URL, "createObjectURL");
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    fireEvent.click(screen.getByLabelText("Download file"));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(save).not.toHaveBeenCalled();
    expect((click.mock.instances[0] as HTMLAnchorElement).href).toBe(url);
    expect(sessionId ? downloadBlob : downloadWorkdirBlob).toHaveBeenCalledWith(expect.objectContaining({ id: "srv_a" }), sessionId ?? fx.workdir, path);
    expect(click).toHaveBeenCalled();
    save.mockRestore();
    click.mockRestore();
  });
});


it("shows download failures and disables repeated clicks while pending", async () => {
  let rejectDownload!: (error: Error) => void;
  downloadBlob.mockReturnValue(new Promise<string>((_, reject) => { rejectDownload = reject; }));
  const fx = fixtureData();
  fx.contents["docs/bands.png"].name = "empty.txt";
  fx.contents["docs/bands.png"].content = "";
  renderBody({ ...fx, blobs: undefined });
  const button = screen.getByLabelText("Download file") as HTMLButtonElement;
  fireEvent.click(button);
  expect(button.disabled).toBe(true);
  rejectDownload(new ApiError(404, "not_found", "File no longer exists"));
  await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.stringContaining("Download failed:")));
  expect(button.disabled).toBe(false);
});
