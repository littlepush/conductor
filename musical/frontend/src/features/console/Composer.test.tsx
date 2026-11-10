// Issue #114 回归测试：空白草稿页「上次选择」回填的弹回循环。
// 记忆只剩 template 非空（provider 随模板缺省的创建形态）时，用户把 TEMPLATE
// 选回 none 会让草稿回到五框全空、回填门槛重新满足——修复前 effect 会把记忆
// 里的模板写回去，none 永远选不上；修复后同一挂载期内只回填一次，none 保持。
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router";

import type { MetadataProviderEntry, ServerEntry, Template } from "../../lib/api/types";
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
vi.mock("../../lib/api/turns", () => ({ cancelTurn: vi.fn() }));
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

function renderComposer() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/"]}>
        <Composer server={SERVER} session={null} draftKey={DRAFT_KEY_BLANK} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function templateTrigger(): HTMLElement {
  // TEMPLATE 是 composer 五下拉的第一个（Select 触发器为 role=combobox）
  return screen.getAllByRole("combobox")[0];
}

beforeEach(() => {
  useDraftStore.setState({ drafts: {} });
  getLastSelectedMock.mockReset();
  listTemplatesMock.mockReset();
  fetchMetadataMock.mockReset();
  listTemplatesMock.mockResolvedValue({ items: TEMPLATES });
  fetchMetadataMock.mockResolvedValue({ data: { providers: PROVIDERS } });
});

describe("空白草稿「上次选择」回填一次性开关（Issue #114）", () => {
  it("记忆只剩 template 非空时回填 TEMPLATE（既有功能不变）", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });
  });

  it("选 none 后保持 none，不再被记忆写回（弹回循环回归）", async () => {
    getLastSelectedMock.mockResolvedValue(TEMPLATE_ONLY_MEMORY);
    renderComposer();
    await waitFor(() => {
      expect(templateTrigger().textContent).toContain("Archetector");
    });

    fireEvent.click(templateTrigger());
    const noneOption = await screen.findByRole("option", { name: "none" });
    fireEvent.click(noneOption);
    expect(templateTrigger().textContent).toContain("none");

    // 放跑若干轮渲染：修复前回填 effect 在此期间把记忆写回，值弹回 Archetector
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 120));
    });
    expect(templateTrigger().textContent).toContain("none");
    expect(templateTrigger().textContent).not.toContain("Archetector");
    // 草稿里 template 确实是 null（发送参数按单一模式走）
    expect(useDraftStore.getState().drafts[DRAFT_KEY_BLANK]?.template).toBeNull();
  });

  it("无记忆（全空记录）不回填，TEMPLATE 维持 none", async () => {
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
