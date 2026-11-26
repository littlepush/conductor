import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { BranchDraft, StepDraft } from "./model";
import { TransitionPanel } from "./TransitionPanel";

function stepDraft(id: string): StepDraft {
  return {
    id,
    type: "agent",
    provider: "p",
    agent: null,
    thoughtLevel: null,
    workdir: undefined,
    timeoutSeconds: null,
    config: "x",
    extraInputs: [],
    extraInputTitles: {},
    routing: [],
    outputs: [
      { name: "v", format: { type: "enum", values: ["approve", "requires changes"] }, updateMode: "overwrite" },
      { name: "tags", format: { type: "list", items: { type: "string" } }, updateMode: "overwrite" },
    ],
    extra: {},
  };
}

function detectorDraft(id: string): StepDraft {
  return {
    id,
    type: "loop_count_detector",
    agent: null,
    thoughtLevel: null,
    workdir: undefined,
    timeoutSeconds: null,
    detector: { watch: "review", limit: 3 },
    config: "",
    extraInputs: [],
    extraInputTitles: {},
    routing: [],
    outputs: [],
    extra: {},
  };
}

function branchDraft(id = "t1"): BranchDraft {
  return {
    id,
    when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "approve", values: [] }] },
    to: { kind: "steps", ids: ["b"] },
  };
}

const noop = () => undefined;





describe("TransitionPanel(step panel)", () => {
  function renderPanel(branches: BranchDraft[], overrides?: { selectedBranchId?: string | null; step?: StepDraft; watchedStepIds?: string[] }) {
    const onPatchBranch = vi.fn();
    const onSelectBranch = vi.fn();
    const onAddBranch = vi.fn();
    const onAddElse = vi.fn();
    const onSetMode = vi.fn();
    const onRemoveBranch = vi.fn();
    render(
      <TransitionPanel
        fromStep={overrides?.step ?? stepDraft("a")}
        branches={branches}
        selectedBranchId={overrides?.selectedBranchId ?? null}
        stepIds={["a", "b"]}
        watchedStepIds={overrides?.watchedStepIds ?? []}
        onPatchBranch={onPatchBranch}
        onSelectBranch={onSelectBranch}
        onAddBranch={onAddBranch}
        onAddElse={onAddElse}
        onSetMode={onSetMode}
        onRemoveBranch={onRemoveBranch}
      />,
    );
    return { onPatchBranch, onSelectBranch, onAddBranch, onAddElse, onSetMode, onRemoveBranch };
  }

  it("edits target history for sub-template rules and clears it on END", () => {
    const step = { ...stepDraft("work"), type: "sub_template" as const };
    const branch = { ...branchDraft(), conversation: "new" as const };
    const { onPatchBranch } = renderPanel([branch], { step });
    fireEvent.click(screen.getByRole("radio", { name: "Reuse" }));
    expect(onPatchBranch).toHaveBeenCalledWith(branch.id, { conversation: "reuse" });
    expect(screen.getByRole("radio", { name: "Conditional" })).toBeTruthy();
    fireEvent.click(screen.getAllByRole("combobox").find((el) => el.textContent?.includes("b"))!);
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatchBranch).toHaveBeenLastCalledWith(branch.id, { to: { kind: "end" }, conversation: undefined });
  });

  it("= (if / else if / else), title", () => {
    renderPanel([
      { ...branchDraft("t1"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "requires changes", values: [] }] } },
      { ...branchDraft("t2"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "approve", values: [] }] } },
      { ...branchDraft("t3"), when: { kind: "otherwise" } },
    ]);
    expect(screen.getByText("Transition")).toBeTruthy();
    expect(screen.getByText("if")).toBeTruthy();
    expect(screen.getByText("else if")).toBeTruthy();
    expect(screen.getByText("else")).toBeTruthy();

    expect(screen.getByText("Conditional")).toBeTruthy();
    expect(screen.getByText("Always")).toBeTruthy();

    expect(screen.getAllByText("On Match Action")).toHaveLength(2);
  });

  it("when Always and server", () => {
    const { onSetMode } = renderPanel([
      branchDraft("t1"),
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    const alwaysRadio = screen.getByRole("radio", { name: "Always" });
    expect(alwaysRadio.getAttribute("aria-disabled")).toBe("true");
    expect(alwaysRadio.getAttribute("title")).toBe("when=true must be the only rule — delete the other rules first");

    fireEvent.click(alwaysRadio);
    expect(onSetMode).not.toHaveBeenCalled();
  });

  it("without / (#149:Always = match under)", () => {
    renderPanel([{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]);


    expect(screen.queryByText("=")).toBeNull();
    expect(screen.queryByText("∈")).toBeNull();
    expect(screen.queryByPlaceholderText("entry")).toBeNull();
    expect(screen.queryByPlaceholderText("value")).toBeNull();

    expect(screen.queryByText("Add condition (AND)")).toBeNull();
  });

  it("Always mode (when:true section) switch Conditional:onSetMode(false)", () => {
    const onSetMode = vi.fn();
    render(
      <TransitionPanel
        fromStep={stepDraft("a")}
        branches={[{ id: "t1", when: { kind: "true" }, to: { kind: "steps", ids: ["b"] } }]}
        selectedBranchId="t1"
        stepIds={["a", "b"]}
        watchedStepIds={[]}
        onPatchBranch={noop}
        onSelectBranch={noop}
        onAddBranch={noop}
        onAddElse={noop}
        onSetMode={onSetMode}
        onRemoveBranch={noop}
      />,
    );
    fireEvent.click(screen.getByRole("radio", { name: "Conditional" }));
    expect(onSetMode).toHaveBeenCalledWith(false);
  });

  it("onSelectBranch(panel → during line)", () => {
    const { onSelectBranch } = renderPanel([
      branchDraft("t1"),
      { ...branchDraft("t2"), when: { kind: "otherwise" } },
    ]);
    fireEvent.click(screen.getByRole("button", { name: "branch 1 (if)" }));
    expect(onSelectBranch).toHaveBeenCalledWith("t1");
    fireEvent.click(screen.getByRole("button", { name: "branch 2 (else)" }));
    expect(onSelectBranch).toHaveBeenCalledWith("t2");
  });

  it("To select END: (#156), END → onPatchBranch({ to: { kind: end } })", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { selectedBranchId: "t1" });

    fireEvent.click(screen.getByText("b"));
    fireEvent.click(screen.getByRole("option", { name: "END" }));
    expect(onPatchBranch.mock.calls[0][0]).toBe("t1");
    expect(onPatchBranch.mock.calls[0][1].to).toEqual({ kind: "end" });
  });

  it("To (#156): show", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), to: { kind: "steps", ids: ["a"] } }],
      { selectedBranchId: "t1" },
    );

    expect(screen.getByText("a")).toBeTruthy();
    expect(screen.queryByText("add target…")).toBeNull();

    fireEvent.click(screen.getByText("a"));
    fireEvent.click(screen.getByRole("option", { name: "b" }));
    expect(onPatchBranch.mock.calls[0][0]).toBe("t1");
    expect(onPatchBranch.mock.calls[0][1].to).toEqual({ kind: "steps", ids: ["b"] });
  });

  it("To (#156): chips and under", () => {
    renderPanel(
      [{ ...branchDraft("t1"), to: { kind: "steps", ids: ["a", "b"] } }],
      { selectedBranchId: "t1" },
    );

    expect(screen.getByText("add target…")).toBeTruthy();
  });

  it("in / / / / Add condition (AND)", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { selectedBranchId: "t1" });

    fireEvent.click(screen.getByText("="));
    fireEvent.click(screen.getByRole("option", { name: "∈" }));
    const firstCall = onPatchBranch.mock.calls[0];
    expect(firstCall[0]).toBe("t1");
    expect(firstCall[1].when).toEqual({
      kind: "conditions",

      atoms: [{ output: "v", op: "in", value: "approve", values: ["approve"] }],
    });

    onPatchBranch.mockClear();
    fireEvent.click(screen.getByText("Add condition (AND)"));
    expect(onPatchBranch.mock.calls[0][1].when.kind).toBe("conditions");

    onPatchBranch.mockClear();
    fireEvent.click(screen.getByRole("button", { name: "remove condition 1" }));
    expect(onPatchBranch.mock.calls[0][1].when).toEqual({ kind: "conditions", atoms: [] });
  });

  it("detector step: select only loop", () => {
    renderPanel(
      [
        {
          id: "t1",
          when: { kind: "conditions", atoms: [{ output: "loop", op: "match", value: "true", values: [] }] },
          to: { kind: "steps", ids: ["b"] },
        },
      ],
      { selectedBranchId: "t1", step: detectorDraft("loop_check") },
    );
    fireEvent.click(screen.getByText("loop"));
    expect(screen.getAllByRole("option", { name: "loop" }).length).toBeGreaterThan(0);
    expect(screen.queryByRole("option", { name: "v" })).toBeNull();
    expect(screen.queryByRole("option", { name: "tags" })).toBeNull();
  });

  // auto_reply (Issue #276, templates.md §4.4.4): the table is fixed to exactly
  // two auto_reply = true/false single-condition rules — the UI no longer
  // offers operations that would create any other shape.
  describe("auto-reply routing rules", () => {
    function autoReplyStep(): StepDraft {
      return {
        ...detectorDraft("gate"),
        type: "auto_reply",
        detector: undefined,
        autoReply: { maxReplyCount: 2, content: "Again" },
      };
    }

    function autoReplyBranch(id: string, value: "true" | "false"): BranchDraft {
      return {
        id,
        when: { kind: "conditions", atoms: [{ output: "auto_reply", op: "match", value, values: [] }] },
        to: { kind: "steps", ids: ["b"] },
      };
    }

    it("hide Mode / Add condition / On Match Action / Add else; delete, only with =", () => {
      renderPanel([autoReplyBranch("t1", "true")], { step: autoReplyStep() });
      expect(screen.queryByText("Conditional")).toBeNull();
      expect(screen.queryByText("Always")).toBeNull();
      expect(screen.queryByText("Add condition (AND)")).toBeNull();
      expect(screen.queryByText("On Match Action")).toBeNull();
      expect(screen.queryByText("Add else")).toBeNull();
      // A second rule can still be added while only one exists.
      expect(screen.getByText("Add branch")).toBeTruthy();
      // The condition row is fixed: no removal button, operator pinned to match (=).
      expect(screen.queryByRole("button", { name: "remove condition 1" })).toBeNull();
      fireEvent.click(screen.getByText("="));
      expect(screen.getAllByRole("option", { name: "=" }).length).toBeGreaterThan(0);
      expect(screen.queryByRole("option", { name: "∈" })).toBeNull();
    });

    it("after hide Add branch()", () => {
      renderPanel([autoReplyBranch("t1", "true"), autoReplyBranch("t2", "false")], { step: autoReplyStep() });
      expect(screen.queryByText("Add branch")).toBeNull();
      expect(screen.queryByText("Add else")).toBeNull();
    });
  });

  it("Add branch else before;Add else only in without default rule when appear", () => {
    const { onAddBranch, onAddElse } = renderPanel([branchDraft("t1")]);
    fireEvent.click(screen.getByText("Add branch"));
    expect(onAddBranch).toHaveBeenCalledWith(1);
    fireEvent.click(screen.getByText("Add else"));
    expect(onAddElse).toHaveBeenCalled();
  });

  it("keeps transition conditions editable when no fallback branch exists", () => {
    renderPanel([
      { ...branchDraft("t1"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "approve", values: [] }] } },
      { ...branchDraft("t2"), when: { kind: "conditions", atoms: [{ output: "v", op: "match", value: "requires changes", values: [] }] } },
      { ...branchDraft("t3"), when: { kind: "otherwise" } },
    ]);
    expect(screen.getByText("Target b has multiple rules without continue; only the first is reachable (order is priority)")).toBeTruthy();
  });

  it("delete current select during", () => {
    const { onRemoveBranch, onSelectBranch } = renderPanel(
      [branchDraft("t1"), branchDraft("t2")],
      { selectedBranchId: "t1" },
    );
    expect(screen.queryByText("Delete branch")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Actions for branch 2" }));
    expect(screen.getByRole("menu", { name: "Branch 2 actions" })).toBeTruthy();
    expect(onSelectBranch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete branch" }));
    expect(onRemoveBranch).toHaveBeenCalledWith("t2");
    expect(onSelectBranch).not.toHaveBeenCalled();
  });

  it("Escape close", () => {
    renderPanel([branchDraft("t1")]);
    const trigger = screen.getByRole("button", { name: "Actions for branch 1" });
    fireEvent.click(trigger);
    expect(screen.getByRole("menuitem", { name: "Delete branch" })).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("menuitem", { name: "Delete branch" }), { key: "Escape" });
    expect(screen.queryByRole("menuitem", { name: "Delete branch" })).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });



  it("step detector of watch when render reset toggle,On trigger reset=true", () => {
    const { onPatchBranch } = renderPanel([branchDraft("t1")], { watchedStepIds: ["b"] });
    expect(screen.getByText("Reset Loop Count")).toBeTruthy();
    fireEvent.click(screen.getByRole("radio", { name: "On" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { reset: true });
  });

  it("detector of watch when do not render reset toggle", () => {
    renderPanel([branchDraft("t1")], { watchedStepIds: [] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("reset toggle", () => {
    renderPanel([{ ...branchDraft("t1"), to: { kind: "steps", ids: ["b", "a"] } }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("end reset toggle", () => {
    renderPanel([{ ...branchDraft("t1"), to: { kind: "end" } }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("continue reset toggle (reset and continue server)", () => {
    renderPanel([{ ...branchDraft("t1"), continue: true }], { watchedStepIds: ["b"] });
    expect(screen.queryByText("Reset Loop Count")).toBeNull();
  });

  it("reset watch step when automatic reset(save)", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), reset: true }],
      { watchedStepIds: ["b"] },
    );

    expect(screen.getByText("Reset Loop Count")).toBeTruthy();

    const toSelect = screen.getAllByRole("combobox").find((el) => el.textContent === "b");
    expect(toSelect).toBeTruthy();
    fireEvent.click(toSelect!);
    fireEvent.click(screen.getByRole("option", { name: "a" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { to: { kind: "steps", ids: ["a"] }, reset: false });
  });

  it("continue Continue when automatic reset", () => {
    const { onPatchBranch } = renderPanel(
      [{ ...branchDraft("t1"), reset: true }],
      { watchedStepIds: ["b"] },
    );
    fireEvent.click(screen.getByRole("radio", { name: "Continue" }));
    expect(onPatchBranch).toHaveBeenCalledWith("t1", { continue: true, reset: false });
  });
});
