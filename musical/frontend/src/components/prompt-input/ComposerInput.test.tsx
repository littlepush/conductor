





import { cleanup, fireEvent, render } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ComposerInput, serializeComposerText, type ComposerInputHandle } from "./ComposerInput";

const NAMES = new Set(["how-to-coding", "make-design"]);

afterEach(() => {
  cleanup();
});


function setup(initialValue: string, onKeyDown = vi.fn()) {
  let text = initialValue;
  const onChange = vi.fn((next: string) => {
    text = next;
  });
  const onPickFiles = vi.fn();
  const ref = createRef<ComposerInputHandle>();
  const view = render(
    <ComposerInput
      ref={ref}
      value={text}
      skillNames={NAMES}
      placeholder="Type a message…"
      menuOpen={false}
      onChange={onChange}
      onKeyDown={onKeyDown}
      onSlashToken={vi.fn()}
      onFocus={vi.fn()}
      onBlur={vi.fn()}
      onPickFiles={onPickFiles}
    />,
  );
  const editor = view.container.querySelector("[data-composer-input]") as HTMLElement;
  expect(editor).not.toBeNull();
  return {
    view,
    rerender: view.rerender,
    editor,
    ref,
    onChange,
    onPickFiles,
    onKeyDown,
    getText: () => text,
  };
}


function setupTyped(initialValue: string, onKeyDown = vi.fn()) {
  return setup(initialValue, onKeyDown);
}

describe("serialize and rebuild", () => {
  it("external value during tokenization when", () => {
    const { editor } = setup("/how-to-coding 先重构 /make-design 再实现");
    const chips = editor.querySelectorAll("[data-skill]");
    expect(chips).toHaveLength(2);
    expect(serializeComposerText(editor)).toBe("/how-to-coding 先重构 /make-design 再实现");
  });

  it("during tokenization (path / partially implemented /) keep plain text", () => {
    const { editor } = setup("/etc/hosts 与 /how-to 和 /make-design, 以及");
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(0);
    expect(editor.textContent).toBe("/etc/hosts 与 /how-to 和 /make-design, 以及");
  });

  it("external value and when ()", () => {
    const { editor, onChange } = setup("");
    editor.textContent = "hello";
    fireEvent.input(editor);
    expect(onChange).toHaveBeenCalledWith("hello");

    const firstChild = editor.firstChild;
    fireEvent.input(editor);
    expect(editor.firstChild).toBe(firstChild);
  });

  it("send clear (external value change) empty open", () => {
    const { editor, rerender } = setupTyped("/how-to-coding 已完成");
    rerender(
      <ComposerInput
        value=""
        skillNames={NAMES}
        placeholder="Type a message…"
        menuOpen={false}
        onChange={vi.fn()}
        onKeyDown={vi.fn()}
        onSlashToken={vi.fn()}
        onFocus={vi.fn()}
        onBlur={vi.fn()}
        onPickFiles={vi.fn()}
      />,
    );
    expect(editor.textContent).toBe("");
    expect(editor.dataset.empty).toBe("true");
  });
});

describe("(Issue #117)", () => {
  it("div block and \\n", () => {
    const { editor } = setup("");
    editor.innerHTML = "<div>line1</div><div>line2</div><div>line3</div>";
    expect(serializeComposerText(editor)).toBe("line1\nline2\nline3");
  });

  it("Issue #117 empty br", () => {
    const { editor } = setup("");


    editor.innerHTML = "line1<div><br></div>";
    expect(serializeComposerText(editor)).toBe("line1\n");

    editor.innerHTML = "line1<div>line2</div>";
    expect(serializeComposerText(editor)).toBe("line1\nline2");
  });

  it("text and after, also \\n", () => {
    const { editor } = setup("");
    editor.innerHTML = "a<div>b</div>c";
    expect(serializeComposerText(editor)).toBe("a\nb\nc");
    editor.innerHTML = "<div>a</div><span>x</span>";
    expect(serializeComposerText(editor)).toBe("a\nx");
  });

  it("br model of empty (under br)", () => {
    const { editor } = setup("");
    editor.innerHTML = "<br>";
    expect(serializeComposerText(editor)).toBe("\n");
    editor.innerHTML = "line1<br>line2";
    expect(serializeComposerText(editor)).toBe("line1\nline2");
  });
});

describe("input method composition", () => {
  it("does not emit changes until composition ends", () => {
    const { editor, onChange } = setup("");
    fireEvent.compositionStart(editor);
    editor.textContent = "重";
    fireEvent.input(editor, { nativeEvent: { isComposing: true } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.compositionEnd(editor);
    editor.textContent = "重构";
    fireEvent.input(editor);
    expect(onChange).toHaveBeenLastCalledWith("重构");
  });
});

describe("keyboard routing", () => {
  it("Enter preventDefault(send route)", () => {
    const onKeyDown = vi.fn((event: { defaultPrevented: boolean; preventDefault: () => void }) => {
      event.preventDefault();
    });
    const { editor } = setupTyped("有内容", onKeyDown);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: false });
    expect(onKeyDown).toHaveBeenCalled();
    expect(editor.textContent).toBe("有内容");
  });

  it("⇧Enter text node (pre-wrap render, \\n)", () => {
    const { editor, getText } = setupTyped("第一行");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
    expect(getText()).toBe("第一行\n");
  });

  it("⇧⏎ execCommand insertLineBreak, serialize preserve line break (Issue #103/#117)", () => {







    const doc = document as unknown as {
      execCommand?: (cmd: string, ui: boolean, value?: string) => boolean;
    };
    const original = doc.execCommand;
    const calls: unknown[][] = [];
    doc.execCommand = (cmd, ui, value) => {
      calls.push([cmd, ui, value]);




      const inserted = cmd === "insertLineBreak" ? "\n" : value;
      const sel = document.getSelection();
      if (sel && sel.rangeCount > 0 && inserted !== undefined) {
        const range = sel.getRangeAt(0);
        const textNode = document.createTextNode(inserted);
        range.deleteContents();
        range.insertNode(textNode);
        range.setStartAfter(textNode);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      return true;
    };
    try {
      const { editor, getText } = setupTyped("你好");
      const node = editor.firstChild as Text;
      document.getSelection()?.collapse(node, node.data.length);
      fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
      expect(calls).toEqual([["insertLineBreak", undefined, undefined]]);
      expect(getText()).toBe("你好\n");
    } finally {
      if (original === undefined) {
        delete doc.execCommand;
      } else {
        doc.execCommand = original;
      }
    }
  });

  it("composition phase ⇧⏎ also run execCommand (Issue #103)", () => {
    const doc = document as unknown as {
      execCommand?: (cmd: string, ui: boolean, value?: string) => boolean;
    };
    const original = doc.execCommand;
    const calls: unknown[][] = [];
    doc.execCommand = (cmd, ui, value) => {
      calls.push([cmd, ui, value]);




      const inserted = cmd === "insertLineBreak" ? "\n" : value;
      const sel = document.getSelection();
      if (sel && sel.rangeCount > 0 && inserted !== undefined) {
        const range = sel.getRangeAt(0);
        const textNode = document.createTextNode(inserted);
        range.deleteContents();
        range.insertNode(textNode);
        range.setStartAfter(textNode);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      return true;
    };
    try {
      const { editor, getText } = setupTyped("你好");
      const node = editor.firstChild as Text;
      document.getSelection()?.collapse(node, node.data.length);
      fireEvent.compositionStart(editor);
      fireEvent.keyDown(editor, { key: "Enter", shiftKey: true, isComposing: true });
      expect(getText()).toBe("你好");
      fireEvent.compositionEnd(editor);
      expect(calls).toEqual([["insertLineBreak", undefined, undefined]]);
      expect(getText()).toBe("你好\n");
    } finally {
      if (original === undefined) {
        delete doc.execCommand;
      } else {
        doc.execCommand = original;
      }
    }
  });

  it("⇧⏎ after continue input, serialize preserve line break (Issue #117)", () => {




    const doc = document as unknown as {
      execCommand?: (cmd: string, ui: boolean, value?: string) => boolean;
    };
    const original = doc.execCommand;
    doc.execCommand = (cmd, _ui, value) => {
      const inserted = cmd === "insertLineBreak" ? "\n" : value;
      const sel = document.getSelection();
      if (sel && sel.rangeCount > 0 && inserted !== undefined) {
        const range = sel.getRangeAt(0);
        const textNode = document.createTextNode(inserted);
        range.deleteContents();
        range.insertNode(textNode);
        range.setStartAfter(textNode);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      }
      return true;
    };
    try {
      const { editor, getText } = setupTyped("第一行");
      const node = editor.firstChild as Text;
      document.getSelection()?.collapse(node, node.data.length);
      fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
      expect(getText()).toBe("第一行\n");

      const newlineNode = Array.from(editor.childNodes).find(
        (n) => n.nodeType === Node.TEXT_NODE && n.textContent === "\n",
      ) as Text;
      editor.insertBefore(document.createTextNode("第二行"), newlineNode.nextSibling);
      fireEvent.input(editor);
      expect(getText()).toBe("第一行\n第二行");
    } finally {
      if (original === undefined) {
        delete doc.execCommand;
      } else {
        doc.execCommand = original;
      }
    }
  });

  it("⇧⏎ line break after under before when, after (Issue #103)", () => {




    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      frames.push(cb);
      return frames.length;
    });
    try {
      const { editor, getText } = setupTyped("你好");
      const selection = document.getSelection();
      const textNode = editor.firstChild as Text;
      selection?.collapse(textNode, textNode.data.length);
      fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
      expect(getText()).toBe("你好\n");

      selection?.collapse(textNode, textNode.data.length);

      frames.forEach((cb) => cb(performance.now()));
      const after = document.getSelection();
      expect(after?.anchorNode).toBe(editor);
      const newlineIndex = Array.from(editor.childNodes).findIndex(
        (n) => n.nodeType === Node.TEXT_NODE && n.textContent === "\n",
      );
      expect(newlineIndex).toBeGreaterThan(-1);
      expect(after?.anchorOffset).toBe(newlineIndex + 1);
      expect(getText()).toBe("你好\n");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("⇧⏎ line break after to under () when, (Issue #103)", () => {
    const frames: FrameRequestCallback[] = [];
    vi.stubGlobal("requestAnimationFrame", (cb: FrameRequestCallback) => {
      frames.push(cb);
      return frames.length;
    });
    try {
      const { editor, getText } = setupTyped("你好");
      const selection = document.getSelection();
      const textNode = editor.firstChild as Text;
      selection?.collapse(textNode, textNode.data.length);
      fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
      expect(getText()).toBe("你好\n");

      editor.textContent = "";
      expect(() => frames.forEach((cb) => cb(performance.now()))).not.toThrow();
      expect(editor.textContent).toBe("");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("⇧⏎ after (Issue #74)", () => {
    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);

    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true, isComposing: true });
    expect(getText()).toBe("你好");

    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好\n");
  });

  it("regular compositionEnd (without composition phase ⇧⏎ mark when)", () => {
    const { editor, getText } = setupTyped("你好");
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好");
  });

  it("composition phase ⇧⏎ of keydown report key=Process(macOS Chrome state) when also (Issue #103)", () => {



    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.compositionStart(editor);
    fireEvent.keyDown(editor, {
      key: "Process",
      code: "Enter",
      shiftKey: true,
      isComposing: true,
    });
    expect(getText()).toBe("你好");
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好\n");
  });

  it("during isComposing=false(Safari during) state (Issue #103)", () => {



    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.compositionStart(editor);
    fireEvent.keyDown(editor, {
      key: "Enter",
      shiftKey: true,
      isComposing: false,
    });
    expect(getText()).toBe("你好");
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好\n");
  });

  it("after ⇧⏎(keyCode 229) compositionend (Issue #103)", () => {






    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);

    fireEvent.compositionStart(editor);
    fireEvent.compositionEnd(editor);
    fireEvent.keyDown(editor, {
      key: "Enter",
      shiftKey: true,
      isComposing: false,
      keyCode: 229,
    });
    expect(getText()).toBe("你好\n");
  });

  it("composition phase ⇧⏎ after compositionend lose, new when (Issue #103)", () => {


    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.compositionStart(editor);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true, isComposing: true });

    fireEvent.compositionStart(editor);
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好");
  });
});

describe("paste routing", () => {
  it("plain text (during tokenization)", () => {
    const { editor, getText } = setupTyped("");
    const selection = document.getSelection();
    selection?.collapse(editor, 0);
    fireEvent.paste(editor, {
      clipboardData: { getData: () => "/how-to-coding 开始", files: [] },
    });
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(1);
    expect(getText()).toBe("/how-to-coding 开始");
  });

  it("file (and 📎), text", () => {
    const { editor, onPickFiles, getText } = setupTyped("正文");
    const file = new File(["x"], "shot.png", { type: "image/png" });
    fireEvent.paste(editor, {
      clipboardData: { getData: () => "", files: [file] },
    });
    expect(onPickFiles).toHaveBeenCalledWith([file]);
    expect(getText()).toBe("正文");
  });
});

describe("imperative cursor operations", () => {
  it("caretAtTokenBoundary: text start point / empty after true, during false", () => {
    const { editor, ref } = setupTyped("abc def");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, 0);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    selection?.collapse(node, 2);
    expect(ref.current?.caretAtTokenBoundary()).toBe(false);
    selection?.collapse(node, 4);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
  });

  it("treats an element-anchored caret in an empty editor as a token boundary", () => {



    const { editor, ref } = setup("");
    const selection = document.getSelection();
    selection?.collapse(editor, 0);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("after also", () => {
    const { editor, ref } = setupTyped("/how-to-coding ");

    const selection = document.getSelection();
    selection?.collapse(editor, editor.childNodes.length);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);

    selection?.collapse(editor, 1);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("slashTokenQuery: /tokenization inside return null", () => {
    const { editor, ref } = setupTyped("前缀 /how-to-cod 尾注");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how".length);
    expect(ref.current?.slashTokenQuery()).toBe("how");
    selection?.collapse(node, 2);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("replaceTokenWithSkill: replace + empty cell", () => {
    const { editor, ref, getText } = setupTyped("先 /how-to-cod 再说");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.replaceTokenWithSkill("how-to-coding");
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(1);
    expect(getText()).toBe("先 /how-to-coding 再说");
  });

  it("replaceTokenWithSkill: replace after text node, (Issue #104)", () => {



    const { editor, ref, getText } = setupTyped("先 /how-to-cod 再说");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.replaceTokenWithSkill("how-to-coding");
    const chip = editor.querySelector("[data-skill]") as Element;

    const after = chip.nextSibling;
    expect(after instanceof Text).toBe(true);
    expect((after as Text).textContent).toBe(" 再说");

    expect(selection?.anchorNode).toBe(after);
    expect(selection?.anchorOffset).toBe(1);
    expect(getText()).toBe("先 /how-to-coding 再说");
  });

  it("deleteSlashToken: only delete current confirm remaining text preserve", () => {
    const { editor, ref, getText } = setupTyped("开头 /how-to-cod 结尾");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.deleteSlashToken();
    expect(getText()).toBe("开头  结尾");
  });
});
