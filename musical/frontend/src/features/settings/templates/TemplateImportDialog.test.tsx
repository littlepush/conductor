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
import { ApiError } from "../../../lib/api/request";
import type { MetadataEnvelope, ServerEntry } from "../../../lib/api/types";
import { queryKeys } from "../../../lib/query";
import {
  TemplateImportDialog,
  type TemplateImportDraft,
} from "./TemplateImportDialog";
import type { TemplateFile } from "./templateFile";

vi.mock("../../../lib/api/providers", () => ({
  fetchMetadata: vi.fn(),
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

function renderDialog(draft: TemplateImportDraft, onReady = vi.fn()) {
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
        onReady={onReady}
      />
    </QueryClientProvider>,
  );
  return { ...result, client, onReady };
}

describe("TemplateImportDialog", () => {
  beforeEach(() => {
    vi.mocked(fetchMetadata).mockReset();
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
    const onReady = vi.fn();
    renderDialog(fileDraft(), onReady);

    expect(await screen.findByText("2 providers available")).toBeTruthy();
    const selects = screen.getAllByRole("combobox");
    expect(selects[0].textContent).toContain("opencode");
    expect(selects[1].textContent).toContain("Choose provider");

    fireEvent.click(selects[1]);
    const opencodeOption = screen.getByRole("option", { name: "opencode" });
    expect(opencodeOption.getAttribute("aria-disabled")).toBe("true");
    fireEvent.click(screen.getByRole("option", { name: "kimi" }));
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() => expect(onReady).toHaveBeenCalledTimes(1));
    const content = onReady.mock.calls[0][0];
    expect(content.body.steps.review.providers).toEqual([
      {
        provider: "opencode",
        agent: "reviewer",
        model: "gpt-5",
        thought_level: "high",
      },
      { provider: "kimi" },
    ]);
    expect(content.canvas).toEqual(FILE.canvas);
    expect(screen.getByText("Provider selections complete.")).toBeTruthy();
  });

  it("lets the user remove a candidate while retaining source order", async () => {
    vi.mocked(fetchMetadata).mockResolvedValue({
      data: metadata(["opencode"]),
      cache: "hit",
    });
    const onReady = vi.fn();
    renderDialog(fileDraft(), onReady);

    await screen.findByText("1 providers available");
    fireEvent.click(
      screen.getByRole("button", { name: "Remove provider candidate 2" }),
    );
    fireEvent.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() => expect(onReady).toHaveBeenCalledTimes(1));
    expect(onReady.mock.calls[0][0].body.steps.review.providers).toEqual([
      {
        provider: "opencode",
        agent: "reviewer",
        model: "gpt-5",
        thought_level: "high",
      },
    ]);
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
    const onReady = vi.fn();
    const { client } = renderDialog(fileDraft(file), onReady);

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

    expect(onReady).not.toHaveBeenCalled();
    expect(screen.getByText("Provider 1 of 2")).toBeTruthy();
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
});
