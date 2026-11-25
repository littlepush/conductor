import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { downloadTemplateFile } from "../../features/settings/templates/templateFile";
import {
  deleteTemplate,
  getTemplate,
  listTemplates,
  saveTemplate,
  validateTemplateBody,
} from "../../lib/api/templates";
import type { ServerEntry, Template } from "../../lib/api/types";
import { useServersStore } from "../../stores/servers";
import { TemplatesPage } from "./TemplatesPage";

vi.mock("../../features/settings/hooks", () => ({
  useServersHealth: () => [{ kind: "ok", info: {}, latencyMs: 1 }],
}));

vi.mock("../../lib/fixture", () => ({
  useFixture: () => ({ kind: "off" }),
}));

vi.mock("../../lib/api/templates", () => ({
  deleteTemplate: vi.fn(),
  getTemplate: vi.fn(),
  listTemplates: vi.fn(),
  saveTemplate: vi.fn(),
  validateTemplateBody: vi.fn(),
}));

vi.mock(
  "../../features/settings/templates/templateFile",
  async (importOriginal) => {
    const actual =
      await importOriginal<
        typeof import("../../features/settings/templates/templateFile")
      >();
    return { ...actual, downloadTemplateFile: vi.fn() };
  },
);

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "LOCAL",
  baseUrl: "http://127.0.0.1:4590",
  auth: { type: "none" },
  createdAt: "2026-11-25T00:00:00Z",
};

const SECOND_SERVER: ServerEntry = {
  ...SERVER,
  id: "srv_second",
  name: "SECOND",
  baseUrl: "http://127.0.0.1:4591",
};

const TEMPLATE: Template = {
  name: "review",
  body: {
    name: "review",
    entry: "check",
    steps: {
      check: {
        provider: "opencode",
        routing: [{ when: true, to: "end" }],
      },
    },
  },
  canvas: { version: 3, nodes: [] },
  created_at: "2026-11-25T00:00:00Z",
  updated_at: "2026-11-25T00:00:00Z",
  warnings: [],
};

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <TemplatesPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("TemplatesPage import and export entries", () => {
  beforeEach(() => {
    useServersStore.setState({
      servers: [SERVER],
      activeServerId: SERVER.id,
    });
    vi.mocked(listTemplates)
      .mockReset()
      .mockResolvedValue({
        items: [TEMPLATE],
        total: 1,
      });
    vi.mocked(getTemplate).mockReset().mockResolvedValue(TEMPLATE);
    vi.mocked(deleteTemplate).mockReset();
    vi.mocked(validateTemplateBody).mockReset().mockResolvedValue({
      errors: [],
      warnings: [],
    });
    vi.mocked(saveTemplate).mockReset().mockResolvedValue(TEMPLATE);
    vi.mocked(downloadTemplateFile).mockReset();
  });

  it("places export after edit and delete and downloads the full detail", async () => {
    renderPage();
    const row = await screen.findByRole("row");
    const actions = within(row).getAllByRole("button");
    expect(actions.map((button) => button.getAttribute("aria-label"))).toEqual([
      "edit review",
      "delete review",
      "export review",
    ]);

    fireEvent.click(actions[2]);
    const checkbox = screen.getByRole("checkbox", {
      name: "Include provider settings",
    });
    expect(checkbox).toHaveProperty("checked", false);
    fireEvent.click(checkbox);
    fireEvent.click(screen.getByRole("button", { name: "Export" }));

    await waitFor(() =>
      expect(getTemplate).toHaveBeenCalledWith(SERVER, "review"),
    );
    expect(downloadTemplateFile).toHaveBeenCalledWith(
      expect.objectContaining({
        format_version: 1,
        include_provider_settings: true,
        body: TEMPLATE.body,
        canvas: TEMPLATE.canvas,
      }),
    );
  });

  it("opens a JSON-only picker and displays format errors without metadata requests", async () => {
    renderPage();
    await screen.findByRole("button", { name: /IMPORT/ });
    const input = screen.getByLabelText(
      "Choose template JSON file",
    ) as HTMLInputElement;
    expect(input.accept).toBe(".json,application/json");
    const click = vi.spyOn(input, "click");
    fireEvent.click(screen.getByRole("button", { name: /IMPORT/ }));
    expect(click).toHaveBeenCalledTimes(1);

    const invalidFile = {
      name: "broken.json",
      arrayBuffer: async () => new TextEncoder().encode("{").buffer,
    };
    Object.defineProperty(input, "files", {
      configurable: true,
      value: [invalidFile],
    });
    fireEvent.change(input);

    expect(
      await screen.findByText("Choose a valid template JSON file."),
    ).toBeTruthy();
    expect(screen.getByText("The file is not valid JSON.")).toBeTruthy();
  });

  it("discards a file read that finishes after the active server changes", async () => {
    renderPage();
    await screen.findByRole("button", { name: /IMPORT/ });
    const input = screen.getByLabelText(
      "Choose template JSON file",
    ) as HTMLInputElement;
    let resolveRead: ((value: ArrayBuffer) => void) | undefined;
    const read = new Promise<ArrayBuffer>((resolve) => {
      resolveRead = resolve;
    });
    const file = {
      name: "human-only.json",
      arrayBuffer: () => read,
    };
    Object.defineProperty(input, "files", {
      configurable: true,
      value: [file],
    });

    fireEvent.change(input);
    act(() => {
      useServersStore.setState({
        servers: [SERVER, SECOND_SERVER],
        activeServerId: SECOND_SERVER.id,
      });
    });
    act(() => {
      useServersStore.setState({
        servers: [SERVER, SECOND_SERVER],
        activeServerId: SERVER.id,
      });
    });
    await act(async () => {
      resolveRead?.(
        new TextEncoder().encode(
          JSON.stringify({
            format_version: 1,
            include_provider_settings: false,
            body: {
              name: "human-only",
              entry: "approval",
              steps: {
                approval: {
                  type: "human",
                  routing: [{ when: true, to: "end" }],
                },
              },
            },
            canvas: null,
          }),
        ).buffer,
      );
      await read;
    });

    expect(screen.queryByText("No provider choices are required.")).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("creates the imported template and refreshes the target server list", async () => {
    renderPage();
    await screen.findByRole("button", { name: /IMPORT/ });
    const input = screen.getByLabelText(
      "Choose template JSON file",
    ) as HTMLInputElement;
    const file = {
      name: "human-only.json",
      arrayBuffer: async () =>
        new TextEncoder().encode(
          JSON.stringify({
            format_version: 1,
            include_provider_settings: false,
            body: {
              name: "human-only",
              entry: "approval",
              steps: {
                approval: {
                  type: "human",
                  routing: [{ when: true, to: "end" }],
                },
              },
            },
            canvas: null,
          }),
        ).buffer,
    };
    Object.defineProperty(input, "files", {
      configurable: true,
      value: [file],
    });
    fireEvent.change(input);

    const importButton = await screen.findByRole("button", { name: "Import" });
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    await waitFor(() => expect(saveTemplate).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(listTemplates).toHaveBeenCalledTimes(2));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not close a new server import when an earlier server request succeeds", async () => {
    let resolveOldSave: ((template: Template) => void) | undefined;
    vi.mocked(saveTemplate).mockImplementationOnce(
      () =>
        new Promise<Template>((resolve) => {
          resolveOldSave = resolve;
        }),
    );
    renderPage();
    await screen.findByRole("button", { name: /IMPORT/ });
    const firstInput = screen.getByLabelText(
      "Choose template JSON file",
    ) as HTMLInputElement;
    const fileBody = (name: string) => ({
      format_version: 1,
      include_provider_settings: false,
      body: {
        name,
        entry: "approval",
        steps: {
          approval: {
            type: "human",
            routing: [{ when: true, to: "end" }],
          },
        },
      },
      canvas: null,
    });
    Object.defineProperty(firstInput, "files", {
      configurable: true,
      value: [
        {
          name: "first.json",
          arrayBuffer: async () =>
            new TextEncoder().encode(JSON.stringify(fileBody("first"))).buffer,
        },
      ],
    });
    fireEvent.change(firstInput);

    const firstImport = await screen.findByRole("button", { name: "Import" });
    await waitFor(() => expect(firstImport).toHaveProperty("disabled", false));
    fireEvent.click(firstImport);
    await waitFor(() => expect(saveTemplate).toHaveBeenCalledTimes(1));

    act(() => {
      useServersStore.setState({
        servers: [SERVER, SECOND_SERVER],
        activeServerId: SECOND_SERVER.id,
      });
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    const secondInput = screen.getByLabelText(
      "Choose template JSON file",
    ) as HTMLInputElement;
    Object.defineProperty(secondInput, "files", {
      configurable: true,
      value: [
        {
          name: "second.json",
          arrayBuffer: async () =>
            new TextEncoder().encode(JSON.stringify(fileBody("second"))).buffer,
        },
      ],
    });
    fireEvent.change(secondInput);
    expect(await screen.findByText("Target server · SECOND")).toBeTruthy();

    await act(async () => {
      resolveOldSave?.(TEMPLATE);
      await Promise.resolve();
    });

    expect(screen.getByText("Target server · SECOND")).toBeTruthy();
    expect(
      screen.getByRole("textbox", { name: "Template name" }),
    ).toHaveProperty("value", "second");
  });
});
