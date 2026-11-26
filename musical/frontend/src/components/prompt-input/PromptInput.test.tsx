




import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PromptInput, type PromptInputHandle } from "./PromptInput";
import type { MetadataProviderEntry } from "../../lib/api/types";

const PROVIDERS: MetadataProviderEntry[] = [
  {
    provider: "opencode",
    ok: true,
    agents: [],
    models: [],
    thought_levels: [],
    skills: [{ name: "how-to-coding", description: "dev" }],
  },
] as unknown as MetadataProviderEntry[];

afterEach(() => {
  cleanup();
});


function setup(props: Partial<Parameters<typeof PromptInput>[0]> = {}) {
  let text = props.value ?? "";
  const onChange = vi.fn((next: string) => {
    text = next;
  });
  const view = render(<PromptInput value={text} providers={PROVIDERS} onChange={onChange} {...props} />);
  const editor = view.container.querySelector("[data-composer-input]") as HTMLElement;
  expect(editor).not.toBeNull();
  return {
    view,
    rerender: view.rerender,
    editor,
    onChange,
    getText: () => text,
  };
}


function collapseCaret(editor: HTMLElement) {
  document.getSelection()?.collapse(editor, 0);
}

describe("PromptInput(shared input)", () => {
  it("opens skill suggestions at a slash boundary and inserts the selected skill on Enter", () => {
    const onSkillPicked = vi.fn();
    const { editor, getText } = setup({ onSkillPicked });

    collapseCaret(editor);
    fireEvent.keyDown(editor, { key: "/" });
    expect(screen.getByRole("listbox")).toBeTruthy();



    editor.textContent = "/";
    const node = editor.firstChild as Text;
    document.getSelection()?.collapse(node, node.data.length);
    fireEvent.input(editor);
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(getText()).toBe("/how-to-coding ");
    expect(onSkillPicked).toHaveBeenCalled();

    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("slashEnabled=false ();Esc close", () => {
    const { editor, rerender } = setup({ slashEnabled: false });
    collapseCaret(editor);
    fireEvent.keyDown(editor, { key: "/" });
    expect(screen.queryByRole("listbox")).toBeNull();

    rerender(<PromptInput value="" providers={PROVIDERS} onChange={vi.fn()} />);
    collapseCaret(editor);
    fireEvent.keyDown(editor, { key: "/" });
    expect(screen.getByRole("listbox")).toBeTruthy();
    fireEvent.keyDown(editor, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("open when Enter(without ⇧) run onEnter not provided onEnter keep default line break", () => {
    const onEnter = vi.fn();
    const { editor, getText } = setup({ value: "body", onEnter });
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(onEnter).toHaveBeenCalledTimes(1);
    expect(getText()).toBe("body");

    const plain = setup({ value: "body" });
    fireEvent.keyDown(plain.editor, { key: "Enter" });

    expect(plain.getText()).toBe("body");
  });

  it("not provided onPickFiles when file text unaffected (Instruction without)", () => {
    const { editor, getText } = setup({ value: "body" });
    const file = new File(["x"], "shot.png", { type: "image/png" });
    expect(() =>
      fireEvent.paste(editor, {
        clipboardData: { getData: () => "", files: [file] },
      }),
    ).not.toThrow();
    expect(getText()).toBe("body");
  });
});

describe("PromptInput focus (Issue #204: when)", () => {
  it("ref.focus() contenteditable", () => {
    const ref = createRef<PromptInputHandle>();
    render(<PromptInput ref={ref} value="" providers={PROVIDERS} onChange={() => undefined} />);
    expect(document.activeElement).not.toBe(ref.current);
    ref.current?.focus();
    const editor = document.querySelector("[data-composer-input]") as HTMLElement | null;
    expect(editor).not.toBeNull();
    expect(document.activeElement).toBe(editor);
  });
});
