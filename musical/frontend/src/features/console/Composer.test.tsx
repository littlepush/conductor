



import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import type { MetadataProviderEntry, ServerEntry, SessionDetail, Template } from "../../lib/api/types";
import type { Draft } from "../../stores/draft";
import type { SessionTimeline } from "./timeline/model";
import { useTimelineStore } from "./timeline/store";
import { DRAFT_KEY_BLANK, useDraftStore } from "../../stores/draft";
import { Composer } from "./Composer";

const getLastSelectedMock = vi.fn();
const listTemplatesMock = vi.fn();
const fetchMetadataMock = vi.fn();

vi.mock("../../lib/api/lastSelected", () => ({
  getLastSelected: (...args: unknown[]) => getLastSelectedMock(...args),
}));
vi.mock("../../lib/api/templates", () => ({
  listTemplates: (...args: unknown[]) => listTemplatesMock(...args),
}));
vi.mock("../../lib/api/providers", () => ({
  fetchMetadata: (...args: unknown[]) => fetchMetadataMock(...args),
}));
vi.mock("../../lib/api/sessions", () => ({
  createSession: vi.fn(),
  appendTurn: vi.fn(),
}));
vi.mock("../../lib/api/turns", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api/turns")>();
  return {
    ...actual,
    cancelTurn: vi.fn(),
    submitHumanInput: (...args: unknown[]) => submitHumanInputMock(...args),
  };
});
const submitHumanInputMock = vi.fn();
vi.mock("../../lib/api/uploads", () => ({ uploadFiles: vi.fn() }));
vi.mock("../../lib/fixture", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/fixture")>();
  return { ...actual, useFixture: () => ({ kind: "off" }) };
});

const SERVER = {
  id: "srv_a",
  name: "local",
  baseUrl: "http://127.0.0.1:4099",
  auth: { kind: "none" },
  createdAt: "2026-11-11T00:00:00Z",
} as unknown as ServerEntry;

const PROVIDERS = [
  {
    provider: "zcode",
    ok: true,
    agents: [],
    thought_levels: [],
    models: [],
  },
] as unknown as MetadataProviderEntry[];

const TEMPLATES = [
  { name: "Archetector", body: {}, created_at: "", updated_at: "", warnings: [] },
] as unknown as Template[];

const TEMPLATE_ONLY_MEMORY = {
  provider: null,
  agent: null,
  thought_level: null,
  model: null,
  template: "Archetector",
  updated_at: "2026-11-10T16:42:44.813Z",
};

const NO_MEMORY = {
  provider: null,
  agent: null,
  thought_level: null,
  model: null,
  template: null,
  updated_at: null,
};

function renderComposer(session: SessionDetail | null = null, draftKey = DRAFT_KEY_BLANK) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <Composer server={SERVER} session={session} draftKey={draftKey} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}


function waitingTimeline(
  jobId: string,
  form: { kind: string; options: string[] },
): SessionTimeline {
  return {
    turns: {
      tn_wait: {
        turn: {
          turn_id: "tn_wait",
          session_id: "cs_1",
          provider: "zcode",
          status: "running",
          created_at: "2026-11-14T10:00:00",
          template_name: "dev-pipeline",
          wait_kind: "declared",
          waiting_request: null,
        },
        jobs: [
          {
            job_id: jobId,
            turn_id: "tn_wait",
            session_id: "cs_1",
            kind: "step",
            step_id: "human_review",
            status: "waiting_human",
            wait_kind: "declared",
            waiting_request: {
              kind: form.kind,
              title: "please write under under hazel snow wave iris",
              description: "",
              options: form.options,
            },
          },
        ],
      },
    },
    order: ["tn_wait"],
    queue: [],
  } as unknown as SessionTimeline;
}

const SESSION = {
  session_id: "cs_1",
} as unknown as SessionDetail;


function queuedDraft(text: string, withAttachment = false): Draft {
  return {
    text,
    attachments: withAttachment
      ? [{ name: "a.png", uri: "file://a.png", size: 1024 }]
      : [],
    provider: null,
    agent: null,
    thoughtLevel: null,
    template: null,
    model: null,
    workdir: "",
    updatedAt: 1,
  };
}

function templateTrigger(): HTMLElement {

  return screen.getAllByRole("combobox")[0];
}

beforeEach(() => {
  useDraftStore.setState({ drafts: {} });
  useTimelineStore.setState({ sessions: {} });
  submitHumanInputMock.mockReset();
  submitHumanInputMock.mockResolvedValue({ job_id: "jb_wait", status: "completed" });
  getLastSelectedMock.mockReset();
  listTemplatesMock.mockReset();
  fetchMetadataMock.mockReset();
  listTemplatesMock.mockResolvedValue({ items: TEMPLATES });
  fetchMetadataMock.mockResolvedValue({ data: { providers: PROVIDERS } });
});

describe("empty metadata selection behavior (Issue #114)", () => {
  it("only template non-empty when backfill TEMPLATE(with)", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });
  });

  it("select none after keep none, ()", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });

    fireEvent.click(templateTrigger());
    const noneOption = await screen.findByRole("option", { name: "none" });
    fireEvent.click(noneOption);
    expect(templateTrigger().textContent).toContain("none");


    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
    });
    expect(templateTrigger().textContent).toContain("none");
    expect(templateTrigger().textContent).not.toContain("Archetector");

    expect(useDraftStore.getState().drafts[DRAFT_KEY_BLANK]?.template).toBeNull();
  });

  it("without (full empty record) willow,TEMPLATE none", async () => {
    getLastSelectedMock.mockResolvedValue(NO_MEMORY);
    renderComposer();
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
    });
    expect(templateTrigger().textContent).toContain("none");
    expect(templateTrigger().textContent).not.toContain("Archetector");
    expect(useDraftStore.getState().drafts[DRAFT_KEY_BLANK]?.template ?? null).toBeNull();
  });
});

describe("declared · input (Issue #204)", () => {
  it("waiting appear: under attachment button hide, input text, button INTERRUPT+SUBMIT", () => {

    useDraftStore.setState({ drafts: { cs_1: queuedDraft("sky violet dune bay during of message", true) } });
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    renderComposer(SESSION, "cs_1");


    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor.getAttribute("data-placeholder")).toBe("Type your input… ⏎ submit · ⇧⏎ newline");
    expect(screen.getByRole("button", { name: "INTERRUPT" })).toBeTruthy();
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    expect(submit.disabled).toBe(true);

    for (const box of screen.getAllByRole("combobox")) {
      expect((box as HTMLElement).getAttribute("aria-disabled")).toBe("true");
    }

    expect(screen.queryByRole("button", { name: "Attach files" })).toBeNull();
  });

  it("input state (draft text leave unchanged),SUBMIT submit {text} to waiting turn", async () => {
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    useDraftStore.setState({ drafts: { cs_1: queuedDraft("sky violet dune bay during of message") } });
    renderComposer(SESSION, "cs_1");

    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor).not.toBeNull();
    fireEvent.input(editor, { target: { textContent: "under pine stone wood hill test" } });
    const submit = screen.getByRole("button", { name: "SUBMIT" }) as HTMLButtonElement;
    await waitFor(() => {
      expect(submit.disabled).toBe(false);
    });
    fireEvent.click(submit);
    await waitFor(() => {
      expect(submitHumanInputMock).toHaveBeenCalledWith(
        expect.objectContaining({ id: "srv_a" }),
        "cs_1",
        "tn_wait",
        { text: "under pine stone wood hill test" },
    );
    });

    const draft = useDraftStore.getState().drafts["cs_1"];
    expect(draft?.text).toBe("sky violet dune bay during of message");
  });

  it("verdict state (enum step) primary input area keep normal send state", () => {
    useTimelineStore.setState({
      sessions: {
        "srv_a/cs_1": waitingTimeline("jb_wait", {
          kind: "verdict",
          options: ["approve", "requires changes"],
        }),
      },
    });
    renderComposer(SESSION, "cs_1");
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
    const editor = document.querySelector("[data-composer-input]") as HTMLElement;
    expect(editor.getAttribute("data-placeholder")).not.toBe(
      "Type your input… ⏎ submit · ⇧⏎ newline",
    );
  });

  it("waiting (job): restore message input state", async () => {
    useTimelineStore.setState({
      sessions: { "srv_a/cs_1": waitingTimeline("jb_wait", { kind: "input", options: [] }) },
    });
    renderComposer(SESSION, "cs_1");
    expect(screen.getByRole("button", { name: "SUBMIT" })).toBeTruthy();


    act(() => {
      useTimelineStore.setState({
        sessions: {
          "srv_a/cs_1": {
            turns: {
              tn_wait: {
                turn: { turn_id: "tn_wait", status: "completed" },
                jobs: [],
              },
            },
            order: ["tn_wait"],
            queue: [],
          } as unknown as SessionTimeline,
        },
      });
    });
    expect(screen.queryByRole("button", { name: "SUBMIT" })).toBeNull();
    expect(screen.queryByRole("button", { name: "INTERRUPT" })).toBeNull();
  });
});
