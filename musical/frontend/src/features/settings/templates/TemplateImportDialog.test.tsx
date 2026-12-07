import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchMetadata } from "../../../lib/api/providers";
import { saveTemplate, validateTemplateBody } from "../../../lib/api/templates";
import { ApiError } from "../../../lib/api/request";
import type { MetadataEnvelope, ServerEntry } from "../../../lib/api/types";
import { queryKeys } from "../../../lib/query";
import { createUuid } from "../../../lib/uuid";
import {
  TemplateImportDialog,
  type TemplateImportDraft,
} from "./TemplateImportDialog";
import type { TemplateFile } from "./templateFile";

vi.mock("../../../lib/api/providers", () => ({
  fetchMetadata: vi.fn(),
}));

vi.mock("../../../lib/api/templates", () => ({
  saveTemplate: vi.fn(),
  validateTemplateBody: vi.fn(),
}));

vi.mock("../../../lib/uuid", () => ({
  createUuid: vi.fn(),
}));

const SERVER: ServerEntry = {
  id: "srv_local",
  name: "LOCAL",
  baseUrl: "http://127.0.0.1:4590",
  auth: { type: "none" },
  createdAt: "2026-11-25T00:00:00Z",
};

const FILE: TemplateFile = {
  format_version: 1,
  include_provider_settings: true,
  body: {
    name: "review",
    entry: "review",
    steps: {
      review: {
        providers: [
          {
            provider: "opencode",
            agent: "reviewer",
            model: "gpt-5",
            thought_level: "high",
          },
          { provider: "zcode", agent: "build" },
        ],
        routing: [{ when: true, to: "end" }],
      },
    },
  },
  canvas: { version: 3, nodes: [] },
};

function metadata(
  providers: string[],
  collecting: string[] = [],
): MetadataEnvelope {
  return {
    generated_at: "2026-11-25T00:00:00Z",
    collecting,
    providers: providers.map((provider) => ({
      provider,
      ok: true,
      agent: null,
      scope: { mode: "global", workdir: null },
      duration_ms: 1,
    })),
  };
}

function fileDraft(file: TemplateFile = FILE): TemplateImportDraft {
  return {
    id: 1,
    serverId: SERVER.id,
    fileName: "review.template.json",
    kind: "file",
    file,
  };
}

function renderDialog(
  draft: TemplateImportDraft,
  onImported = vi.fn().mockResolvedValue(undefined),
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const result = render(
    <QueryClientProvider client={client}>
      <TemplateImportDialog
        draft={draft}
        server={SERVER}
        onCancel={() => undefined}
        onChooseAnotherFile={() => undefined}
        onImported={onImported}
      />
    </QueryClientProvider>,
  );
  return { ...result, client, onImported };
}

describe("TemplateImportDialog", () => {
  beforeEach(() => {
    vi.mocked(fetchMetadata).mockReset();
    vi.mocked(validateTemplateBody).mockReset().mockResolvedValue({
      errors: [],
      warnings: [],
    });
    let uuidSequence = 0;
    vi.mocked(createUuid)
      .mockReset()
      .mockImplementation(() => {
        uuidSequence += 1;
        return `f084f10e-9ec4-4f6c-ae00-${String(uuidSequence).padStart(12, "0")}`;
      });
    vi.mocked(saveTemplate).mockReset().mockResolvedValue({
      name: "review",
      body: FILE.body,
      canvas: FILE.canvas,
      created_at: "2026-11-25T00:00:00Z",
      updated_at: "2026-11-25T00:00:00Z",
      warnings: [],
    });
  });

  it("shows a file error before requesting provider metadata", () => {
    renderDialog({
      id: 1,
      serverId: SERVER.id,
      fileName: "broken.json",
      kind: "error",
      error: {
        code: "provider_config",
        message: "Expected a provider candidate object.",
        path: ["body", "steps", "review", "providers", 1],
      },
    });

    expect(screen.getByText("Choose a valid template JSON file.")).toBeTruthy();
    expect(screen.getByText("body.steps.review.providers[1]")).toBeTruthy();
    expect(fetchMetadata).not.toHaveBeenCalled();
  });

  it("preselects an available matching provider and clears overrides after a change", async () => {
    vi.mocked(fetchMetadata).mockResolvedValue({
      data: metadata(["opencode", "kimi"]),
      cache: "hit",
    });
    renderDialog(fileDraft());

    expect(await screen.findByText("2 providers available")).toBeTruthy();
    const selects = screen.getAllByRole("combobox");
    expect(selects[0].textContent).toContain("opencode");
    expect(selects[1].textContent).toContain("Choose provider");

    fireEvent.click(selects[1]);
    const opencodeOption = screen.getByRole("option", { name: "opencode" });
    expect(opencodeOption.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(screen.getByRole("option", { name: "kimi" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("Review")).toBeTruthy();
    await waitFor(() =>
      expect(validateTemplateBody).toHaveBeenCalledWith(
        SERVER,
        expect.objectContaining({
          steps: {
            review: expect.objectContaining({
              providers: [
                {
                  provider: "opencode",
                  agent: "reviewer",
                  model: "gpt-5",
                  thought_level: "high",
                },
                { provider: "kimi" },
              ],
            }),
          },
        }),
      ),
    );
  });

  it("lets the user remove a candidate while retaining source order", async () => {
    vi.mocked(fetchMetadata).mockResolvedValue({
      data: metadata(["opencode"]),
      cache: "hit",
    });
    renderDialog(fileDraft());

    await screen.findByText("1 providers available");
    fireEvent.click(
      screen.getByRole("button", { name: "Remove provider candidate 2" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("Review")).toBeTruthy();
    await waitFor(() =>
      expect(validateTemplateBody).toHaveBeenCalledWith(
        SERVER,
        expect.objectContaining({
          steps: {
            review: expect.objectContaining({
              providers: [
                {
                  provider: "opencode",
                  agent: "reviewer",
                  model: "gpt-5",
                  thought_level: "high",
                },
              ],
            }),
          },
        }),
      ),
    );
  });

  it("returns to an earlier page when its provider becomes unavailable", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: true,
      body: {
        name: "multi-step",
        entry: "review",
        steps: {
          review: {
            provider: "opencode",
            routing: [{ when: true, to: "publish" }],
          },
          publish: {
            provider: "kimi",
            routing: [{ when: true, to: "end" }],
          },
        },
      },
      canvas: null,
    };
    vi.mocked(fetchMetadata).mockResolvedValue({
      data: metadata(["opencode", "kimi"]),
      cache: "hit",
    });
    const { client, onImported } = renderDialog(fileDraft(file));

    expect(await screen.findByText("2 providers available")).toBeTruthy();
    expect(screen.getByText("Provider 1 of 2")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(screen.getByText("Provider 2 of 2")).toBeTruthy();

    act(() => {
      client.setQueryData(
        queryKeys.metadata(SERVER.id, undefined),
        metadata(["kimi"]),
      );
    });
    expect(await screen.findByText("1 providers available")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    expect(onImported).not.toHaveBeenCalled();
    expect(screen.getByText("Provider 1 of 2")).toBeTruthy();
    expect(
      screen.getByText(
        "A selected provider is no longer available. Choose an available provider before continuing.",
      ),
    ).toBeTruthy();
  });

  it("blocks Import when a selected provider becomes unavailable on the review page", async () => {
    vi.mocked(fetchMetadata).mockResolvedValue({
      data: metadata(["opencode", "kimi"]),
      cache: "hit",
    });
    const { client } = renderDialog(fileDraft());

    expect(await screen.findByText("2 providers available")).toBeTruthy();
    const selects = screen.getAllByRole("combobox");
    fireEvent.click(selects[1]);
    fireEvent.click(screen.getByRole("option", { name: "kimi" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(await screen.findByText("Review")).toBeTruthy();

    act(() => {
      client.setQueryData(
        queryKeys.metadata(SERVER.id, undefined),
        metadata(["opencode"]),
      );
    });

    expect(await screen.findByText("Provider selection changed")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import" })).toHaveProperty(
      "disabled",
      true,
    );
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByText("Provider 1 of 1")).toBeTruthy();
    expect(
      screen.getByText(
        "A selected provider is no longer available. Choose an available provider before continuing.",
      ),
    ).toBeTruthy();
  });

  it("uses a plain request for Retry and refresh=true only for Refresh providers", async () => {
    vi.mocked(fetchMetadata)
      .mockRejectedValueOnce(
        new ApiError(503, "metadata_unavailable", "Unavailable."),
      )
      .mockResolvedValueOnce({ data: metadata([]), cache: "hit" })
      .mockResolvedValueOnce({
        data: metadata([], ["opencode"]),
        cache: "hit",
      });
    renderDialog(fileDraft());

    expect(await screen.findByText("Could not load providers.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("No providers available.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Refresh providers" }));

    await waitFor(() => expect(fetchMetadata).toHaveBeenCalledTimes(3));
    expect(vi.mocked(fetchMetadata).mock.calls[0]).toEqual([SERVER]);
    expect(vi.mocked(fetchMetadata).mock.calls[1]).toEqual([SERVER]);
    expect(vi.mocked(fetchMetadata).mock.calls[2]).toEqual([
      SERVER,
      undefined,
      true,
    ]);
    expect(
      await screen.findByText(/Collecting provider metadata… opencode/),
    ).toBeTruthy();
  });

  it("skips metadata when the template has no provider choices", () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "human-only",
        entry: "approval",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: null,
    };
    renderDialog(fileDraft(file));

    expect(screen.getByText("No provider choices are required.")).toBeTruthy();
    expect(fetchMetadata).not.toHaveBeenCalled();
  });

  it("validates the final name and creates a new template when warnings are present", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "human-only",
        entry: "approval",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: { version: 3, nodes: [] },
    };
    vi.mocked(validateTemplateBody).mockResolvedValue({
      errors: [],
      warnings: ["The approval step is not reachable from the entry step."],
    });
    const onImported = vi.fn().mockResolvedValue(undefined);
    renderDialog(fileDraft(file), onImported);

    const nameInput = screen.getByRole("textbox", { name: "Template name" });
    fireEvent.change(nameInput, { target: { value: "human-copy" } });

    await waitFor(() =>
      expect(validateTemplateBody).toHaveBeenLastCalledWith(
        SERVER,
        expect.objectContaining({ name: "human-copy" }),
      ),
    );
    expect(screen.getByText("1 warning")).toBeTruthy();
    const importButton = screen.getByRole("button", { name: "Import" });
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    await waitFor(() => expect(saveTemplate).toHaveBeenCalledTimes(1));
    expect(saveTemplate).toHaveBeenCalledWith(SERVER, {
      request_id: expect.any(String),
      original_name: null,
      original: null,
      body: expect.objectContaining({ name: "human-copy" }),
      canvas: file.canvas,
    });
    expect(onImported).toHaveBeenCalledWith(SERVER.id, 1);
  });

  it("keeps Import disabled while template validation reports errors", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "invalid-template",
        entry: "missing",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: null,
    };
    vi.mocked(validateTemplateBody).mockResolvedValue({
      errors: ["entry must reference an existing step"],
      warnings: [],
    });
    renderDialog(fileDraft(file));

    expect(await screen.findByText("1 error")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Import" })).toHaveProperty(
      "disabled",
      true,
    );
    expect(saveTemplate).not.toHaveBeenCalled();
  });

  it("reports a request preparation error without saving", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "human-only",
        entry: "approval",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: null,
    };
    vi.mocked(createUuid).mockImplementationOnce(() => {
      throw new Error("Random source unavailable.");
    });
    renderDialog(fileDraft(file));

    const importButton = screen.getByRole("button", { name: "Import" });
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    expect(
      await screen.findByText(
        "Could not prepare the import request. Random source unavailable.",
      ),
    ).toBeTruthy();
    expect(saveTemplate).not.toHaveBeenCalled();
  });

  it("keeps the review open and focuses the name after a name conflict", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "human-only",
        entry: "approval",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: null,
    };
    vi.mocked(saveTemplate)
      .mockRejectedValueOnce(
        new ApiError(409, "template_exists", "Template already exists."),
      )
      .mockResolvedValueOnce({
        name: "human-copy",
        body: { ...file.body, name: "human-copy" },
        canvas: null,
        created_at: "2026-11-25T00:00:00Z",
        updated_at: "2026-11-25T00:00:00Z",
        warnings: [],
      });
    const onImported = vi.fn().mockResolvedValue(undefined);
    renderDialog(fileDraft(file), onImported);

    const importButton = screen.getByRole("button", { name: "Import" });
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    const conflict = await screen.findByText(
      "A template with this name already exists. Choose another name.",
    );
    expect(conflict).toBeTruthy();
    const nameInput = screen.getByRole("textbox", { name: "Template name" });
    await waitFor(() => expect(document.activeElement).toBe(nameInput));
    const firstRequestId = vi.mocked(saveTemplate).mock.calls[0][1].request_id;

    fireEvent.change(nameInput, { target: { value: "human-copy" } });
    await waitFor(() =>
      expect(validateTemplateBody).toHaveBeenLastCalledWith(
        SERVER,
        expect.objectContaining({ name: "human-copy" }),
      ),
    );
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    await waitFor(() => expect(saveTemplate).toHaveBeenCalledTimes(2));
    expect(vi.mocked(saveTemplate).mock.calls[1][1].request_id).not.toBe(
      firstRequestId,
    );
    expect(onImported).toHaveBeenCalledWith(SERVER.id, 1);
  });

  it("retries an unknown request result with the same content and request ID", async () => {
    const file: TemplateFile = {
      format_version: 1,
      include_provider_settings: false,
      body: {
        name: "human-only",
        entry: "approval",
        steps: {
          approval: { type: "human", routing: [{ when: true, to: "end" }] },
        },
      },
      canvas: null,
    };
    vi.mocked(saveTemplate)
      .mockRejectedValueOnce(new TypeError("Failed to fetch"))
      .mockResolvedValueOnce({
        name: "human-only",
        body: file.body,
        canvas: null,
        created_at: "2026-11-25T00:00:00Z",
        updated_at: "2026-11-25T00:00:00Z",
        warnings: [],
      });
    const onImported = vi.fn();
    renderDialog(fileDraft(file), onImported);

    const importButton = screen.getByRole("button", { name: "Import" });
    await waitFor(() => expect(importButton).toHaveProperty("disabled", false));
    fireEvent.click(importButton);

    expect(
      await screen.findByText(/The import request result is unknown/),
    ).toBeTruthy();
    const nameInput = screen.getByRole("textbox", { name: "Template name" });
    expect(nameInput).toHaveProperty("disabled", true);
    expect(screen.getByRole("button", { name: "Back" })).toHaveProperty(
      "disabled",
      true,
    );
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveProperty(
      "disabled",
      true,
    );

    fireEvent.click(importButton);
    await waitFor(() => expect(saveTemplate).toHaveBeenCalledTimes(2));
    const requests = vi.mocked(saveTemplate).mock.calls.map((call) => call[1]);
    expect(requests[1].request_id).toBe(requests[0].request_id);
    expect(requests[1].body).toEqual(requests[0].body);
    expect(onImported).toHaveBeenCalledWith(SERVER.id, 1);
  });
});
