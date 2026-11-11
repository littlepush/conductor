// ComposerInput 富文本输入载体的组件测试（jsdom 可覆盖的部分，设计方案 v2 §4.3）：
// 序列化 / 重建往返、行内节点渲染、输入法组合期静默、Enter 发送路由、
// ⇧⏎ 换行、纯文本粘贴与文件粘贴分流、命令式光标操作。
// 输入法真机行为（组合文字与节点相邻的光标表现）jsdom 无法模拟，
// 走浏览器实际走查（P5 发布闸门）。

import { cleanup, fireEvent, render } from "@testing-library/react";
import { createRef } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ComposerInput, serializeComposerText, type ComposerInputHandle } from "./ComposerInput";

const NAMES = new Set(["how-to-coding", "make-design"]);

afterEach(() => {
  cleanup();
});

/** 构造受控宿主：value / onChange 走真实 React 状态，模拟 draft.text 单一事实来源。 */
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

/** 本地编辑路径：外部 value 与本地序列化不同时才重建；直接改 DOM + input 事件即视为本地编辑。 */
function setupTyped(initialValue: string, onKeyDown = vi.fn()) {
  return setup(initialValue, onKeyDown);
}

describe("序列化与重建", () => {
  it("外部 value 含命中分词时渲染行内节点；序列化还原原文", () => {
    const { editor } = setup("/how-to-coding 先重构 /make-design 再实现");
    const chips = editor.querySelectorAll("[data-skill]");
    expect(chips).toHaveLength(2);
    expect(serializeComposerText(editor)).toBe("/how-to-coding 先重构 /make-design 再实现");
  });

  it("非命中分词（路径 / 打了一半 / 紧邻标点）保持纯文本", () => {
    const { editor } = setup("/etc/hosts 与 /how-to 和 /make-design, 以及");
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(0);
    expect(editor.textContent).toBe("/etc/hosts 与 /how-to 和 /make-design, 以及");
  });

  it("本地编辑序列化上抛；外部 value 与本地一致时不重建（回环防护）", () => {
    const { editor, onChange } = setup("");
    editor.textContent = "hello";
    fireEvent.input(editor);
    expect(onChange).toHaveBeenCalledWith("hello");
    // 本地编辑后 value 流回相同文本：重建被跳过（DOM 节点引用不变）
    const firstChild = editor.firstChild;
    fireEvent.input(editor);
    expect(editor.firstChild).toBe(firstChild);
  });

  it("发送清空（外部 value 变化）触发重建，空态标记打开", () => {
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

describe("块边界序列化兜底（Issue #117）", () => {
  it("浏览器原生 div 段落形态：块与块之间补 \\n", () => {
    const { editor } = setup("");
    editor.innerHTML = "<div>line1</div><div>line2</div><div>line3</div>";
    expect(serializeComposerText(editor)).toBe("line1\nline2\nline3");
  });

  it("Issue #117 现场形态：块边界计入换行，空块占位 br 不重复计入", () => {
    const { editor } = setup("");
    // execCommand insertText "\n" 在 Chrome 里的真实产物：文本 + 空段落占位，
    // 旧序列化对这种形态会丢换行（发送文本变成 "line1line2"）
    editor.innerHTML = "line1<div><br></div>";
    expect(serializeComposerText(editor)).toBe("line1\n");
    // 换行后继续输入，占位 br 被浏览器移除，文本进入新块
    editor.innerHTML = "line1<div>line2</div>";
    expect(serializeComposerText(editor)).toBe("line1\nline2");
  });

  it("文本与块混排、行内节点紧跟块后，边界同样补 \\n", () => {
    const { editor } = setup("");
    editor.innerHTML = "a<div>b</div>c";
    expect(serializeComposerText(editor)).toBe("a\nb\nc");
    editor.innerHTML = "<div>a</div><span>x</span>";
    expect(serializeComposerText(editor)).toBe("a\nx");
  });

  it("br 模型的空编辑态（编辑器根下孤立 br）仍计一次换行", () => {
    const { editor } = setup("");
    editor.innerHTML = "<br>";
    expect(serializeComposerText(editor)).toBe("\n");
    editor.innerHTML = "line1<br>line2";
    expect(serializeComposerText(editor)).toBe("line1\nline2");
  });
});

describe("输入法组合期静默", () => {
  it("组合期的 input 不序列化上抛，组合结束才结算", () => {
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

describe("键盘路由", () => {
  it("Enter 交给父层 preventDefault（发送路由），编辑器不产生换行", () => {
    const onKeyDown = vi.fn((event: { defaultPrevented: boolean; preventDefault: () => void }) => {
      event.preventDefault();
    });
    const { editor } = setupTyped("有内容", onKeyDown);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: false });
    expect(onKeyDown).toHaveBeenCalled();
    expect(editor.textContent).toBe("有内容");
  });

  it("⇧Enter 插入换行文本节点（pre-wrap 渲染，序列化含 \\n）", () => {
    const { editor, getText } = setupTyped("第一行");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true });
    expect(getText()).toBe("第一行\n");
  });

  it("⇧⏎ 优先走浏览器编辑管线 execCommand insertLineBreak，序列化保留换行（Issue #103/#117）", () => {
    // 回归背景：Range API 插入只改 DOM、不进浏览器编辑管线，Chrome 内部
    // 编辑状态与 DOM 脱节——光标被拉回换行前（用户被迫按两次），换行还会
    // 被随后的输入法组合当作可覆盖内容吞掉（真机取证 "\n\n" → "\nq"）。
    // Issue #117：insertText "\n" 在真机被 Chrome 转成 div 段落块，序列化
    // 丢光所有手打换行；改走 insertLineBreak（真机产物为 "\n" 文本节点）。
    // jsdom 没有实现该命令（现有用例均走 Range 回退），本用例 mock Chrome
    // 真机行为：记录调用并插入真机形态的 DOM（真浏览器中由引擎完成插入与光标维护）
    const doc = document as unknown as {
      execCommand?: (cmd: string, ui: boolean, value?: string) => boolean;
    };
    const original = doc.execCommand;
    const calls: unknown[][] = [];
    doc.execCommand = (cmd, ui, value) => {
      calls.push([cmd, ui, value]);
      // 模拟 Chrome 真机行为（Issue #117 真机实验）：insertLineBreak 在
      // pre-wrap 编辑器里插入 "\n" 文本节点；insertText 系列按传入文本插入。
      // 此前 mock 按 insertText "\n" 模拟，命令形态与真机不符，导致用例
      // 全部通过而真机丢换行——mock 必须贴真机 DOM 产物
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

  it("组合期 ⇧⏎ 的补插同样走 execCommand 编辑管线（Issue #103）", () => {
    const doc = document as unknown as {
      execCommand?: (cmd: string, ui: boolean, value?: string) => boolean;
    };
    const original = doc.execCommand;
    const calls: unknown[][] = [];
    doc.execCommand = (cmd, ui, value) => {
      calls.push([cmd, ui, value]);
      // 模拟 Chrome 真机行为（Issue #117 真机实验）：insertLineBreak 在
      // pre-wrap 编辑器里插入 "\n" 文本节点；insertText 系列按传入文本插入。
      // 此前 mock 按 insertText "\n" 模拟，命令形态与真机不符，导致用例
      // 全部通过而真机丢换行——mock 必须贴真机 DOM 产物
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

  it("⇧⏎ 后继续输入，序列化保留换行（Issue #117 现场回归）", () => {
    // 现场形态：⇧⏎ 本身的换行曾经序列化得到（占位形态侥幸存活），但换行后
    // 继续输入，文本进入浏览器为换行新建的段落块，序列化把它和上一行直接
    // 拼在一起（"* email* sms"）。本用例按真机产物模拟完整链路：
    // ⇧⏎（"\n" 文本节点）→ 继续输入文本 → 序列化必须仍有换行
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
      // 换行后继续输入：在 "\n" 节点之后追加文本节点并触发 input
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

  it("⇧⏎ 换行后下一帧补设光标：光标被外力拉回换行前时，补设把它放回换行之后（Issue #103）", () => {
    // 回归背景：输入法组合结束后的短窗口内，同步设置的光标会被 Chrome 的
    // 组合后选区恢复覆盖——换行符已插入但光标停在换行前，用户看到"没反应"
    // 被迫按第二次。下一帧补设发生在恢复处理之后。jsdom 里没有这套覆盖
    // 行为，用"插入后人为把光标拉回旧位置"模拟被覆盖的后果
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
      // 模拟 Chrome 组合后选区恢复：把光标拉回换行前（"你好"之后）
      selection?.collapse(textNode, textNode.data.length);
      // 下一帧补设：光标回到换行节点之后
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

  it("⇧⏎ 换行后到下一帧之间编辑器被整体重建（节点脱离）时，补设光标安全跳过（Issue #103）", () => {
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
      // 发送清空等外部重建：编辑器子树被整体替换，插入的换行节点脱离文档
      editor.textContent = "";
      expect(() => frames.forEach((cb) => cb(performance.now()))).not.toThrow();
      expect(editor.textContent).toBe("");
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("组合期内 ⇧⏎ 不立即换行，组合结束后补插一次换行（Issue #74）", () => {
    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    // 组合期内的 ⇧⏎：只记标记，让默认行为提交候选词
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true, isComposing: true });
    expect(getText()).toBe("你好");
    // 组合结束（候选上屏）：补插换行
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好\n");
  });

  it("普通 compositionEnd 不补插换行（无组合期 ⇧⏎ 标记时）", () => {
    const { editor, getText } = setupTyped("你好");
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好");
  });

  it("组合期 ⇧⏎ 的 keydown 报 key=Process（macOS Chrome 形态）时同样记标记，组合结束补插换行（Issue #103）", () => {
    // 回归背景：#74 修复的分支只认 key === "Enter"，macOS Chrome 组合期 keydown
    // 的 key 可能报 "Process"（Google Issue Tracker 462227034）→ 分支永不命中，
    // 用户被迫按两次 ⇧⏎。code === "Enter" 补充判定后该形态走组合期分支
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

  it("组合中段按键 isComposing=false（Safari 组合中段形态）凭组件组合状态引用判定，不立即换行（Issue #103）", () => {
    // 回归背景：Safari 组合中段的 keydown 不置 isComposing——只看事件标记会
    // 错走「立即换行」分支，preventDefault 掉输入法提交键并破坏组合。
    // 组件内组合状态引用（compositionstart/end 维护）接管该形态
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

  it("组合已结束后到达的 ⇧⏎（仍带 keyCode 229）立即换行，不再等 compositionend 补插（Issue #103 复测返工）", () => {
    // 回归背景：系统拼音按 Shift 切中英模式会强制结束组合、Safari 提交键的
    // keydown 也在 compositionend 之后到达——此时组合实际已结束，但按键仍带
    // keyCode 229（输入法处理痕迹）。此前三信号判定把 229 当组合期证据，
    // 记补插标记去等一个已经触发过、不会再来的 compositionend，第一次 ⇧⏎
    // 落空、被迫按第二次。现在组合状态引用与 isComposing 均为 false 即视为
    // 非组合期，立即换行
    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    // 组合开始并结束（Shift 切模式形态：compositionend 先于 ⇧⏎ 到达）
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

  it("组合期 ⇧⏎ 置位后 compositionend 丢失，新一轮组合开始时清零标记，结束不误插换行（Issue #103）", () => {
    // 回归背景：补插标记置位后若 compositionend 丢失（事件被吞），残留标记会
    // 在下一次组合结束时误插换行——compositionstart 时清零
    const { editor, getText } = setupTyped("你好");
    const selection = document.getSelection();
    const node = editor.firstChild as Text;
    selection?.collapse(node, node.data.length);
    fireEvent.compositionStart(editor);
    fireEvent.keyDown(editor, { key: "Enter", shiftKey: true, isComposing: true });
    // compositionend 丢失，直接开始下一轮组合
    fireEvent.compositionStart(editor);
    fireEvent.compositionEnd(editor);
    expect(getText()).toBe("你好");
  });
});

describe("粘贴分流", () => {
  it("纯文本粘贴插入并转行内节点（命中分词）", () => {
    const { editor, getText } = setupTyped("");
    const selection = document.getSelection();
    selection?.collapse(editor, 0);
    fireEvent.paste(editor, {
      clipboardData: { getData: () => "/how-to-coding 开始", files: [] },
    });
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(1);
    expect(getText()).toBe("/how-to-coding 开始");
  });

  it("文件粘贴走附件上传链路（与 📎 同一入口），不改变文本", () => {
    const { editor, onPickFiles, getText } = setupTyped("正文");
    const file = new File(["x"], "shot.png", { type: "image/png" });
    fireEvent.paste(editor, {
      clipboardData: { getData: () => "", files: [file] },
    });
    expect(onPickFiles).toHaveBeenCalledWith([file]);
    expect(getText()).toBe("正文");
  });
});

describe("命令式光标操作", () => {
  it("caretAtTokenBoundary：文本起点 / 空白之后为 true，词中为 false", () => {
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

  it("空白输入框（元素锚点光标）也是分词边界——v2 修复回归用例", () => {
    // 回归背景：空编辑器里没有文本子节点，光标锚在编辑器元素本身（offset 0）。
    // 此前 resolveCaret 只认文本节点锚点，元素锚点返回 null → 触发判定恒 false，
    // 空白输入框的首个 "/" 不弹候选（2026-11-07 用户报告）。
    const { editor, ref } = setup("");
    const selection = document.getSelection();
    selection?.collapse(editor, 0);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("元素锚点落在技能节点之后同样是分词边界", () => {
    const { editor, ref } = setupTyped("/how-to-coding ");
    // 子树 = [技能节点, 文本 " "]；元素锚点 offset 2 = 内容末尾
    const selection = document.getSelection();
    selection?.collapse(editor, editor.childNodes.length);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    // 元素锚点 offset 1 = 技能节点之后、文本之前，同样是边界
    selection?.collapse(editor, 1);
    expect(ref.current?.caretAtTokenBoundary()).toBe(true);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("slashTokenQuery：光标在 /分词 内返回过滤词，否则 null", () => {
    const { editor, ref } = setupTyped("前缀 /how-to-cod 尾注");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how".length);
    expect(ref.current?.slashTokenQuery()).toBe("how");
    selection?.collapse(node, 2);
    expect(ref.current?.slashTokenQuery()).toBeNull();
  });

  it("replaceTokenWithSkill：光标处分词替换为行内节点 + 空格", () => {
    const { editor, ref, getText } = setupTyped("先 /how-to-cod 再说");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.replaceTokenWithSkill("how-to-coding");
    expect(editor.querySelectorAll("[data-skill]")).toHaveLength(1);
    expect(getText()).toBe("先 /how-to-coding 再说");
  });

  it("replaceTokenWithSkill：替换后合并相邻文本节点，光标落在单一节点内部（Issue #104）", () => {
    // 回归背景：insertNode 把光标两侧文本分裂成相邻文本节点，光标落在两个
    // 节点的交界处，输入法在此建立组合时首个字符可能被强制以普通文本直接
    // 落入输入框、不进候选。normalize 合并后光标在单一节点内部（空格之后）
    const { editor, ref, getText } = setupTyped("先 /how-to-cod 再说");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.replaceTokenWithSkill("how-to-coding");
    const chip = editor.querySelector("[data-skill]") as Element;
    // 技能节点后只跟一个文本节点（分裂的相邻节点已合并）
    const after = chip.nextSibling;
    expect(after instanceof Text).toBe(true);
    expect((after as Text).textContent).toBe(" 再说");
    // 光标在该节点内部空格之后，不在节点交界
    expect(selection?.anchorNode).toBe(after);
    expect(selection?.anchorOffset).toBe(1);
    expect(getText()).toBe("先 /how-to-coding 再说");
  });

  it("deleteSlashToken：只删当前未确认的分词，其余文本保留", () => {
    const { editor, ref, getText } = setupTyped("开头 /how-to-cod 结尾");
    const node = editor.firstChild as Text;
    const selection = document.getSelection();
    selection?.collapse(node, node.data.indexOf("/how-to-cod") + "/how-to-cod".length);
    ref.current?.deleteSlashToken();
    expect(getText()).toBe("开头  结尾");
  });
});

// ---------- 辅助：带输入法静默外的正常输入 setup（value 回环防护旁路） ----------

