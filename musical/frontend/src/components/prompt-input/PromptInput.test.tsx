// PromptInput 共享输入模块的包装层组件测试（jsdom 可覆盖的部分）：
// "/" 触发弹层、键盘选择回填、onEnter 发送路由、slashEnabled 关闭、
// 无 onPickFiles 时文件黏贴被忽略（Instruction 无附件能力）。
// 输入法真机行为与候选弹层的视觉细节 jsdom 无法模拟，走浏览器实际走查。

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

/** 受控宿主：value / onChange 走真实 React 状态，模拟单一事实来源。 */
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

/** 把光标放进编辑器起点（jsdom 无真实焦点语义，显式建选区供分词边界判定）。 */
function collapseCaret(editor: HTMLElement) {
  document.getSelection()?.collapse(editor, 0);
}

describe("PromptInput（共享输入模块包装层）", () => {
  it("分词边界键入 / 弹出技能候选；Enter 选中回填 /技能名 原文并回调 onSkillPicked", () => {
    const onSkillPicked = vi.fn();
    const { editor, getText } = setup({ onSkillPicked });
    // 空编辑器光标即分词边界（caretAtTokenBoundary 的空态分支）
    collapseCaret(editor);
    fireEvent.keyDown(editor, { key: "/" });
    expect(screen.getByRole("listbox")).toBeTruthy();
    // jsdom 的 keyDown 不落字符（真实键盘默认行为由浏览器完成），手动补 "/"。
    // 顺序必须是：字符 → 重建光标 → input 事件（textContent 赋值会销毁旧光标，
    // 光标缺失时 emitSlashToken 回报 null 会把弹层收起）
    editor.textContent = "/";
    const node = editor.firstChild as Text;
    document.getSelection()?.collapse(node, node.data.length);
    fireEvent.input(editor);
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(getText()).toBe("/how-to-coding ");
    expect(onSkillPicked).toHaveBeenCalled();
    // 选中后弹层收起
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("slashEnabled=false 不弹层（编排模式口径）；Esc 可关闭弹层", () => {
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

  it("弹层未打开时 Enter（无 ⇧）走 onEnter 且不落换行；未传 onEnter 保持默认换行", () => {
    const onEnter = vi.fn();
    const { editor, getText } = setup({ value: "正文", onEnter });
    fireEvent.keyDown(editor, { key: "Enter" });
    expect(onEnter).toHaveBeenCalledTimes(1);
    expect(getText()).toBe("正文");

    const plain = setup({ value: "正文" });
    fireEvent.keyDown(plain.editor, { key: "Enter" });
    // 未传 onEnter：preventDefault 不发生，行为交回编辑器（jsdom 下文本不变即通过）
    expect(plain.getText()).toBe("正文");
  });

  it("未传 onPickFiles 时文件黏贴被忽略、文本不受影响（Instruction 无附件能力）", () => {
    const { editor, getText } = setup({ value: "正文" });
    const file = new File(["x"], "shot.png", { type: "image/png" });
    expect(() =>
      fireEvent.paste(editor, {
        clipboardData: { getData: () => "", files: [file] },
      }),
    ).not.toThrow();
    expect(getText()).toBe("正文");
  });
});

describe("PromptInput focus 转发（Issue #204：接管激活时送焦点）", () => {
  it("ref.focus() 把焦点送进 contenteditable 编辑器", () => {
    const ref = createRef<PromptInputHandle>();
    render(<PromptInput ref={ref} value="" providers={PROVIDERS} onChange={() => undefined} />);
    expect(document.activeElement).not.toBe(ref.current);
    ref.current?.focus();
    const editor = document.querySelector("[data-composer-input]") as HTMLElement | null;
    expect(editor).not.toBeNull();
    expect(document.activeElement).toBe(editor);
  });
});
