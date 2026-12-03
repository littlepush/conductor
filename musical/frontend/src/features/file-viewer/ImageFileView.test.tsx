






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


vi.stubGlobal(
  "ResizeObserver",
  class {
    observe() {}
    unobserve() {}
    disconnect() {}
  },
);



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
      <DrawerBody target={pathTarget()} fixtureFs={fixtureFs} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  readFsRawBlob.mockReset().mockResolvedValue(new Blob([PNG_BYTES], { type: "image/png" }));
});

describe("(and podium raw)", () => {
  it("recognizes supported image extensions case-insensitively", () => {
    for (const name of ["a.png", "b.JPG", "c.svg", "d.avif", "shot.jpeg"]) {
      { expect(isImageName(name)).toBe(true); }
    }
    for (const name of ["a.txt", "b.py", "c.md", "noext", ".hidden", "dir/", ""]) {
      { expect(isImageName(name)).toBe(false); }
    }
  });

  it("mimeForImageName and MIME", () => {
    expect(mimeForImageName("a.png")).toBe("image/png");
    expect(mimeForImageName("B.JPG")).toBe("image/jpeg");
    expect(mimeForImageName("a.txt")).toBeNull();
  });
});

describe("image preview drawer", () => {
  it("shows the workdir without a server label", () => {
    renderBody(fixtureData());
    expect(screen.getByTitle("~/Projects/conductor")).not.toBeNull();
    expect(screen.queryByText("devbox · ~/Projects/conductor")).toBeNull();
  });

  it("fixture state:blobs of dataURL directly render, do not send request, binary", async () => {
    renderBody(fixtureData());
    const img = await screen.findByRole("img");
    expect(img.getAttribute("src")).toBe("data:image/png;base64,iVBORw0KGgo=");
    expect(screen.queryByText(/binary file — preview unavailable/)).toBeNull();
    expect(readFsRawBlob).not.toHaveBeenCalled();

    expect(screen.getByText(/IMAGE · READ-ONLY/)).not.toBeNull();
    expect(screen.queryByRole("tab")).toBeNull();
  });

  it("creates an object URL when the content endpoint returns binary data", async () => {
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

  it("raw failure: error", async () => {
    readFsRawBlob.mockRejectedValue(new Error("boom"));
    const fx = fixtureData();
    renderBody({ ...fx, blobs: undefined });
    await waitFor(() => {
      expect(screen.getByText(/failed to load|boom/)).not.toBeNull();
    });
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("click under under (content text)", async () => {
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
    render(<QueryClientProvider client={client}><DrawerBody target={{ ...pathTarget(), sessionId, path }} fixtureFs={fx} /></QueryClientProvider>);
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
