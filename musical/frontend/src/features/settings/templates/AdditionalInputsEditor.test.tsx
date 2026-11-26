import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import { AdditionalInputsEditor, escapeAdditionalInputTitle } from "./AdditionalInputsEditor";
import type { StepDraft, TemplateDraft } from "./model";

function step(id: string, type: StepDraft["type"] = "agent"): StepDraft {
  return {
    id,
    type,
    provider: type === "agent" ? "p" : undefined,
    config: "Work",
    extraInputs: [],
    extraInputTitles: {},
    routing: [],
    outputs: [],
    extra: {},
  };
}

function draft(): TemplateDraft {
  return {
    name: "demo",
    entry: "design",
    steps: [step("design"), { ...step("each", "for_each"), items: "tasks" }, step("reader")],
    finalResponse: { kind: "last_step" },
    timeoutSeconds: null,
    maxParallel: null,
    onAbnormalExit: "restart",
    maxResumeDepth: null,
    formatter: null,
    extra: {},
  };
}

describe("AdditionalInputsEditor", () => {
  it("shows ordered sources, editable titles, and escaped heading previews", () => {
    render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response", "each.item"]}
        titles={{ "design.step_response": "Plan [v2]" }}
        onChange={() => undefined}
      />,
    );

    expect(screen.getByText("Design · StepResponse")).toBeTruthy();
    expect(screen.getByText("Current iteration item")).toBeTruthy();
    expect(screen.getByText("# Additional Input: Plan \\[v2\\]")).toBeTruthy();
    expect(screen.getByText("# Additional Input: each\\.item")).toBeTruthy();
    expect(screen.getByText("Using artifact name. Add a descriptive title.")).toBeTruthy();
  });

  it("renders a long source and title without changing their text", () => {
    const longKey = "release_preparation_with_policy_review.step_response";
    const longDraft = draft();
    longDraft.steps.splice(1, 0, step("release_preparation_with_policy_review"));
    render(
      <AdditionalInputsEditor
        draft={longDraft}
        excludeStepId="reader"
        values={[longKey]}
        titles={{
          [longKey]: "Customer-facing release notes, risk summary, and rollout instructions",
        }}
        onChange={() => undefined}
      />,
    );

    expect(screen.getByRole("group", { name: "Additional input 1" })).toBeTruthy();
    expect(screen.getByText(longKey)).toBeTruthy();
    expect(screen.getByDisplayValue("Customer-facing release notes, risk summary, and rollout instructions")).toBeTruthy();
  });

  it("shows a server validation error on the matching prompt title", () => {
    const message = "Prompt title must be a non-empty single line.";
    render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response"]}
        titles={{ "design.step_response": "two\nlines" }}
        titleErrors={{ "design.step_response": message }}
        onChange={() => undefined}
      />,
    );

    const input = screen.getByRole("textbox", { name: "Prompt title for design.step_response" });
    expect(input.getAttribute("aria-invalid")).toBe("true");
    expect(screen.getByRole("alert").textContent).toContain(message);
  });

  it("moves inputs without changing their title mapping", () => {
    const onChange = vi.fn();
    const titles = { "design.step_response": "Plan", "each.item": "Current task" };
    render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response", "each.item"]}
        titles={titles}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Move input 1 down" }));
    expect(onChange).toHaveBeenCalledWith(["each.item", "design.step_response"], titles);
  });

  it("supports drag ordering from the grip", () => {
    const onChange = vi.fn();
    render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response", "each.item"]}
        titles={{}}
        onChange={onChange}
      />,
    );
    const dataTransfer = { effectAllowed: "", setData: vi.fn() };
    fireEvent.dragStart(screen.getByRole("button", { name: "Drag input 1" }), { dataTransfer });
    const secondCard = screen.getByText("each.item").parentElement?.parentElement?.parentElement;
    expect(secondCard).toBeTruthy();
    fireEvent.drop(secondCard!, { dataTransfer });

    expect(dataTransfer.setData).toHaveBeenCalledWith("text/plain", "0");
    expect(onChange).toHaveBeenCalledWith(["each.item", "design.step_response"], {});
  });

  it("writes exact title text and removes the mapping when cleared", () => {
    const onChange = vi.fn();
    const view = render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response"]}
        titles={{}}
        onChange={onChange}
      />,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Prompt title for design.step_response" }), {
      target: { value: "  Approved plan  " },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      ["design.step_response"],
      { "design.step_response": "  Approved plan  " },
    );

    view.rerender(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response"]}
        titles={{ "design.step_response": "Approved plan" }}
        onChange={onChange}
      />,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Prompt title for design.step_response" }), {
      target: { value: "" },
    });
    expect(onChange).toHaveBeenLastCalledWith(["design.step_response"], {});
  });

  it("removes the matching title with an input", () => {
    const onChange = vi.fn();
    render(
      <AdditionalInputsEditor
        draft={draft()}
        excludeStepId="reader"
        values={["design.step_response", "each.item"]}
        titles={{ "design.step_response": "Plan", "each.item": "Current task" }}
        onChange={onChange}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Remove input design.step_response" }));
    expect(onChange).toHaveBeenCalledWith(
      ["each.item"],
      { "each.item": "Current task" },
    );
  });

  it("appends a selected source and focuses its prompt title", () => {
    function Harness() {
      const [values, setValues] = useState<string[]>([]);
      const [titles, setTitles] = useState<Record<string, string>>({});
      return (
        <AdditionalInputsEditor
          draft={draft()}
          excludeStepId="reader"
          values={values}
          titles={titles}
          onChange={(nextValues, nextTitles) => {
            setValues(nextValues);
            setTitles(nextTitles);
          }}
        />
      );
    }
    render(<Harness />);

    fireEvent.click(screen.getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "Design · StepResponse" }));
    const title = screen.getByRole("textbox", { name: "Prompt title for design.step_response" });
    expect(document.activeElement).toBe(title);
  });
});

describe("escapeAdditionalInputTitle", () => {
  it("escapes every ASCII punctuation character once", () => {
    expect(escapeAdditionalInputTitle("Plan_[v2]\\ready")).toBe("Plan\\_\\[v2\\]\\\\ready");
  });
});
