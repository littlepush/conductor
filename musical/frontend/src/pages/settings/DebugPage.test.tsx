import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useToastStore } from "../../components/toastStore";
import { listServerDirectories } from "../../lib/api/fs";
import { ApiError } from "../../lib/api/request";
import type { ServerEntry } from "../../lib/api/types";
import { getWebroot, putWebroot } from "../../lib/api/webroot";
import { LOCAL_SERVER_ID } from "../../stores/servers";
import { WEBROOT_SAVED_TOAST, DebugBody, WebRootSection } from "./DebugPage";

// The API modules are mocked: the request behavior under test is which
// server entry receives the calls and with which payload.
vi.mock("../../lib/api/webroot", () => ({
  getWebroot: vi.fn(),
  putWebroot: vi.fn(),
}));

vi.mock("../../lib/api/fs", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api/fs")>();
  return {
    ...actual,
    // The candidate listing never resolves to anything meaningful by default.
    listServerDirectories: vi.fn().mockResolvedValue({ path: "", parent: null, entries: [], truncated: false }),
  };
});

const baseProps = {
  currentDir: "/srv/musical/build-a",
  startupDir: "/srv/musical/startup",
  input: "/srv/musical/build-b",
  onInputChange: () => undefined,
  saveError: null,
  submitting: false,
  completionDirs: null,
  completionDismissed: false,
  onPickDir: () => undefined,
  onSave: () => undefined,
  onReset: () => undefined,
};

const serving = { path: "/srv/musical/build-a", startup_path: "/srv/musical/startup" };

/** The default listing mock: no candidates (the directory input stays quiet). */
function emptyListing() {
  return { path: "", parent: null, entries: [], truncated: false };
}

function makeServer(baseUrl: string, id: string = LOCAL_SERVER_ID): ServerEntry {
  return { id, name: "LOCAL", baseUrl, auth: { type: "none" }, createdAt: "2026-11-20T00:00:00Z" };
}

function renderBody(servers: ServerEntry[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DebugBody servers={servers} fixtureData={null} />
    </QueryClientProvider>,
  );
}

describe("documented behavior", () => {
  it("shows the current directory, startup directory and the note", () => {
    render(<WebRootSection {...baseProps} />);
    expect(screen.getByText("WEB ROOT")).toBeTruthy();
    expect(screen.getByText("Current directory")).toBeTruthy();
    expect(screen.getByText("/srv/musical/build-a")).toBeTruthy();
    expect(screen.getByText("Startup directory")).toBeTruthy();
    expect(screen.getByText("/srv/musical/startup")).toBeTruthy();
    expect(
      screen.getByText("Temporary setting. Restarting podium restores the startup directory."),
    ).toBeTruthy();
  });

  it("calls onSave / onReset and disables both buttons while submitting", () => {
    const onSave = vi.fn();
    const onReset = vi.fn();
    const { rerender } = render(
      <WebRootSection {...baseProps} onSave={onSave} onReset={onReset} />,
    );
    fireEvent.click(screen.getByRole("button", { name: "SAVE" }));
    fireEvent.click(screen.getByRole("button", { name: "RESET" }));
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onReset).toHaveBeenCalledTimes(1);

    rerender(<WebRootSection {...baseProps} onSave={onSave} onReset={onReset} submitting />);
    expect(screen.getByRole("button", { name: "SAVE" })).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "RESET" })).toHaveProperty("disabled", true);
  });

  it("keeps the input and shows the API error after a failed save", () => {
    render(
      <WebRootSection
        {...baseProps}
        saveError="bad_request · path is not an existing directory: /tmp/nope"
      />,
    );
    expect(screen.getByRole("alert").textContent).toContain("path is not an existing directory");
  });

  it("lists directory candidates and fills the input on pick without saving", () => {
    const onInputChange = vi.fn();
    const onPickDir = vi.fn();
    render(
      <WebRootSection
        {...baseProps}
        input="/srv/musical/b"
        onInputChange={onInputChange}
        completionDirs={["/srv/musical/build-a", "/srv/musical/build-b"]}
        onPickDir={onPickDir}
      />,
    );
    expect(screen.getByRole("listbox")).toBeTruthy();
    expect(screen.getByText("build-a")).toBeTruthy();
    expect(screen.getByText("/srv/musical/build-b")).toBeTruthy();
    fireEvent.click(screen.getByRole("option", { name: /build-b/ }));
    expect(onPickDir).toHaveBeenCalledWith("/srv/musical/build-b");
    // Picking a candidate only fills the input: it never saves.
    expect(onInputChange).not.toHaveBeenCalled();
  });

  it("hides candidates after dismissal", () => {
    render(
      <WebRootSection
        {...baseProps}
        completionDirs={["/srv/musical/build-a"]}
        completionDismissed
      />,
    );
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("exposes the saved toast text for the S3.9.1 anatomy page", () => {
    expect(WEBROOT_SAVED_TOAST).toBe("Web root updated. Reload the page to use it.");
  });
});

describe("DebugBody requests", () => {
  beforeEach(() => {
    vi.mocked(getWebroot).mockReset().mockResolvedValue(serving);
    vi.mocked(putWebroot).mockReset();
    vi.mocked(listServerDirectories).mockReset().mockResolvedValue(emptyListing());
    useToastStore.setState({ items: [] });
  });

  it("GETs the webroot from the serving podium on open", async () => {
    renderBody([makeServer(window.location.origin)]);
    expect(await screen.findByText("/srv/musical/build-a")).toBeTruthy();
    expect(getWebroot).toHaveBeenCalledWith(
      expect.objectContaining({ baseUrl: window.location.origin }),
    );
  });

  it("matches a server entry whose baseUrl has a trailing slash", async () => {
    renderBody([makeServer(`${window.location.origin}/`)]);
    expect(await screen.findByText("/srv/musical/build-a")).toBeTruthy();
    expect(getWebroot).toHaveBeenCalledTimes(1);
  });

  it("matches equivalent baseUrls by URL semantics (case, default port)", async () => {
    const url = new URL(window.location.origin);
    const variants = [
      // Uppercase scheme/host plus a trailing slash.
      `${url.protocol}//${url.hostname.toUpperCase()}${url.port ? `:${url.port}` : ""}/`,
    ];
    // An explicit default port normalizes away for http without a port.
    if (url.protocol === "http:" && url.port === "") {
      variants.push(`${url.protocol}//${url.hostname}:80/`);
    }
    for (const baseUrl of variants) {
      vi.mocked(getWebroot).mockClear();
      renderBody([makeServer(baseUrl)]);
      expect((await screen.findAllByText("/srv/musical/build-a")).length).toBeGreaterThan(0);
      expect(getWebroot).toHaveBeenCalledTimes(1);
    }
  });

  it("keeps the stored auth but targets the origin root when the entry has a path", async () => {
    const withAuth = {
      ...makeServer(`${window.location.origin}/web`),
      auth: { type: "token" as const, token: "t-1" },
    };
    renderBody([withAuth]);
    expect(await screen.findByText("/srv/musical/build-a")).toBeTruthy();
    expect(getWebroot).toHaveBeenCalledWith(
      expect.objectContaining({ baseUrl: window.location.origin, auth: { type: "token", token: "t-1" } }),
    );
  });

  it("never requests when the local server entry is missing", async () => {
    // Another same-origin entry must not be used: Debug targets the local
    // server only.
    renderBody([makeServer(window.location.origin, "srv_remote")]);
    expect((await screen.findAllByText(/local server entry not found/)).length).toBeGreaterThan(0);
    expect(getWebroot).not.toHaveBeenCalled();
  });

  it("never requests when the local entry points at another origin", async () => {
    renderBody([makeServer("http://elsewhere.example")]);
    expect((await screen.findAllByText(/local server entry not found/)).length).toBeGreaterThan(0);
    expect(getWebroot).not.toHaveBeenCalled();
  });

  it("SAVE PUTs the trimmed input and applies the response", async () => {
    vi.mocked(putWebroot).mockResolvedValue({
      path: "/srv/musical/build-b",
      startup_path: serving.startup_path,
    });
    renderBody([makeServer(window.location.origin)]);
    const input = (await screen.findByLabelText("directory")) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "  /srv/musical/build-b  " } });
    fireEvent.click(screen.getByRole("button", { name: "SAVE" }));

    await waitFor(() =>
      expect(putWebroot).toHaveBeenCalledWith(
        expect.objectContaining({ baseUrl: window.location.origin }),
        "/srv/musical/build-b",
      ),
    );
    // The response path becomes both the current directory and the input.
    await waitFor(() => {
      expect((screen.getByLabelText("directory") as HTMLInputElement).value).toBe(
        "/srv/musical/build-b",
      );
    });
    expect(screen.getAllByText("/srv/musical/build-b").length).toBeGreaterThan(0);
    expect(
      useToastStore.getState().items.some((item) => item.text === WEBROOT_SAVED_TOAST),
    ).toBe(true);
  });

  it("RESET PUTs the startup path through the same endpoint", async () => {
    vi.mocked(putWebroot).mockResolvedValue(serving);
    renderBody([makeServer(window.location.origin)]);
    fireEvent.click(await screen.findByRole("button", { name: "RESET" }));
    await waitFor(() =>
      expect(putWebroot).toHaveBeenCalledWith(
        expect.objectContaining({ baseUrl: window.location.origin }),
        "/srv/musical/startup",
      ),
    );
  });

  it("keeps the input and shows the API error when the PUT fails", async () => {
    vi.mocked(putWebroot).mockRejectedValue(
      new ApiError(400, "bad_request", "path is not an existing directory: /tmp/nope"),
    );
    renderBody([makeServer(window.location.origin)]);
    const input = (await screen.findByLabelText("directory")) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "/tmp/nope" } });
    fireEvent.click(screen.getByRole("button", { name: "SAVE" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("bad_request · path is not an existing directory: /tmp/nope");
    expect((screen.getByLabelText("directory") as HTMLInputElement).value).toBe("/tmp/nope");
    // The current directory is unchanged.
    expect(screen.getByText("/srv/musical/build-a")).toBeTruthy();
  });

  it("loads directory candidates from the server and a pick only fills the input", async () => {
    vi.mocked(listServerDirectories).mockResolvedValue({
      path: "/srv/musical",
      parent: "/srv",
      entries: [
        { name: "build-a", type: "dir", size: null, modified_at: "2026-11-20T00:00:00Z" },
        { name: "build-b", type: "dir", size: null, modified_at: "2026-11-20T00:00:00Z" },
        { name: "notes.txt", type: "file", size: 3, modified_at: "2026-11-20T00:00:00Z" },
      ],
      truncated: false,
    });
    renderBody([makeServer(window.location.origin)]);
    const input = (await screen.findByLabelText("directory")) as HTMLInputElement;
    fireEvent.change(input, { target: { value: "/srv/musical/b" } });

    // The candidates come from GET /api/fs on the serving podium, dirs only.
    await waitFor(() =>
      expect(listServerDirectories).toHaveBeenCalledWith(
        expect.objectContaining({ baseUrl: window.location.origin }),
        "/srv/musical",
      ),
    );
    const listbox = await screen.findByRole("listbox");
    expect(listbox.textContent).toContain("build-a");
    expect(listbox.textContent).toContain("build-b");
    expect(listbox.textContent).not.toContain("notes.txt");

    fireEvent.click(screen.getByRole("option", { name: /build-b/ }));
    // Picking a candidate fills the input with the picked directory...
    await waitFor(() =>
      expect((screen.getByLabelText("directory") as HTMLInputElement).value).toBe(
        "/srv/musical/build-b",
      ),
    );
    // ...and never saves: PUT stays untouched.
    expect(putWebroot).not.toHaveBeenCalled();
  });
});
