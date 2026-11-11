// S2 输入区富文本输入载体（设计方案 v2《输入框行内技能标签》§4.3）：
// contenteditable div 替代 v1 的 <textarea>，目的是承载「行内技能节点」——
// 命中技能清单的 /分词 渲染为不可编辑的行内元素（sparkles 图标 + accent
// 文字 + pill 底色，退格整体删除），视觉对齐 zcode。
//
// 文本仍是唯一事实来源，双向同步规则：
// - DOM → 文本：onInput（非输入法组合期）把子树序列化回纯文本上抛
//   （技能节点 → "/技能名"），draft.text 的写入口径与 v1 完全一致；
// - 文本 → DOM：仅在外部变化（发送清空 / 队列回填 / 切页签草稿 / provider
//   变化导致命中面变化）时重建内容；本地编辑产生的文本与本地序列化一致时
//   跳过重建，防止回环导致光标跳动。
//
// DOM 模型刻意保持极简：子树只有「文本节点 + 换行文本节点 + 技能节点」，
// Enter / ⇧Enter / 粘贴统一插入纯文本（配合 white-space: pre-wrap 渲染
// 换行），不做块级元素——序列化才不会碎，输入法组合也不会被块级结构打断。
//
// 已知限制（有意接受）：浏览器原生撤销（⌘Z）对程序化插入的技能节点的
// 还原不保证完整；撤销丢失的最坏结果是文字回到纯文本形态，draft.text
// 始终正确（文本事实来源不受影响）。

import {
  forwardRef,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
} from "react";

import { inputMaxHeight, inputMinHeight } from "./heights";
import { scanSkillTokens } from "./skillToken";
import styles from "./promptInput.module.css";

export interface ComposerInputHandle {
  focus(): void;
  /** 光标移到内容末尾（选中候选 / 外部重建后的落点）。 */
  caretToEnd(): void;
  /** 光标前的字符是否处于分词边界（文本起点或空白之后）——"/" 触发判定用。 */
  caretAtTokenBoundary(): boolean;
  /** 光标所在 "/分词" 的过滤词（" / " 之后的字符）；不在该形态时返回 null。 */
  slashTokenQuery(): string | null;
  /** 删除光标所在的 "/分词"（从分词首到光标），其余文本不动。 */
  deleteSlashToken(): void;
  /** 把光标所在 "/分词" 替换为行内技能节点 + 尾随空格，光标落在空格之后。 */
  replaceTokenWithSkill(name: string): void;
}

export interface ComposerInputProps {
  value: string;
  /** 当前命中面的技能名集合（provider 决定），供行内节点渲染与手打转节点。 */
  skillNames: Set<string>;
  placeholder: string;
  /** 无障碍名称（contenteditable 的 aria-label），缺省 "Message"。 */
  ariaLabel?: string;
  /** 弹层打开期间为 true：aria 指向高亮候选，且光标 / 选区变化时上报过滤词。 */
  menuOpen: boolean;
  activeDescendant?: string;
  /** DOM 序列化结果（纯文本，含 /技能名 原文）。 */
  onChange(text: string): void;
  /** 弹层键盘路由：父层可 preventDefault 处理（↑↓ / Enter / Tab / Esc / 空格）。 */
  onKeyDown(event: React.KeyboardEvent<HTMLDivElement>): void;
  /** 光标处的 "/分词" 过滤词变化（输入、光标移动时上报；null = 不在分词形态）。 */
  onSlashToken(query: string | null): void;
  onFocus(): void;
  onBlur(): void;
  /** 粘贴 / 拖放携带的文件走附件上传链路（与 📎 同一入口）；不传则文件被忽略
   *  （Instruction 输入框不带附件黏贴能力，Issue #121 决策 5）。 */
  onPickFiles?(files: File[]): void;
}

/** 判断元素是否是技能行内节点。 */
function isSkillNode(node: Node | null): node is Element {
  return node instanceof Element && node.hasAttribute("data-skill");
}

/** 判断是否是浏览器会在编辑器顶层平铺的块级元素（段落容器）。 */
function isBlockElement(el: Element): boolean {
  return el.tagName === "DIV" || el.tagName === "P";
}

/**
 * DOM 子树 → 纯文本：技能节点 → "/名字"，换行元素 → "\n"，其余取文本。
 *
 * 换行有三种 DOM 形态，都要计入（Issue #117）：
 * - "\n" 文本节点：insertLineBreak 在 pre-wrap 编辑器里的实际产物，文本节点原样拼接即保留；
 * - <br>：部分浏览器的 insertLineBreak 产物，转 "\n"；
 * - div / p 块边界：浏览器原生编辑（非本编辑器插入路径）可能产生的段落形态，
 *   块与相邻节点之间补一个 "\n"——只按 DOM 形态硬取文本会把这些换行全部丢掉。
 *
 * 块内唯一的 <br> 是空段落的渲染占位（Chrome 空段落固定长这样），它不表示用户
 * 多按了一次换行，不计入：否则 `line1<div><br></div>` 会序列化出两个 "\n"。
 * 编辑器根元素本身也是块级元素，孤立的 <br>（br 模型编辑器的空编辑态）不算占位。
 */
export function serializeComposerText(root: Element): string {
  let out = "";
  // 块边界判定：非首位的块级元素，或紧跟在块级元素之后的文本 / 行内节点，
  // 两者之间补一个 "\n"。BR 不参与（它自己已经计入一次换行，重复补会翻倍）。
  const appendBoundaryBefore = (node: Node) => {
    const previous = node.previousSibling;
    if (previous === null) {
      return;
    }
    const nodeIsBlock =
      node.nodeType === Node.ELEMENT_NODE && isBlockElement(node as Element);
    const previousIsBlock =
      previous.nodeType === Node.ELEMENT_NODE && isBlockElement(previous as Element);
    if (nodeIsBlock || previousIsBlock) {
      out += "\n";
    }
  };
  const walk = (node: Node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      appendBoundaryBefore(node);
      out += node.textContent ?? "";
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) {
      return;
    }
    const el = node as Element;
    if (el.hasAttribute("data-skill")) {
      appendBoundaryBefore(node);
      out += `/${el.getAttribute("data-skill")}`;
      return;
    }
    if (el.tagName === "BR") {
      const parent = el.parentElement;
      const placeholderInEmptyBlock =
        parent !== null &&
        parent !== root &&
        isBlockElement(parent) &&
        parent.childNodes.length === 1 &&
        parent.firstChild === el;
      if (!placeholderInEmptyBlock) {
        out += "\n";
      }
      return;
    }
    appendBoundaryBefore(node);
    el.childNodes.forEach(walk);
  };
  root.childNodes.forEach(walk);
  return out;
}

/** 构造行内技能节点（sparkles 图标 + 名称；contenteditable=false 退格整体删除）。 */
function createSkillNode(doc: Document, styles: Record<string, string>, name: string): HTMLElement {
  const span = doc.createElement("span");
  span.className = styles.skillToken;
  span.setAttribute("data-skill", name);
  span.setAttribute("contenteditable", "false");
  const icon = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("width", "11");
  icon.setAttribute("height", "11");
  icon.setAttribute("fill", "none");
  icon.setAttribute("stroke", "currentColor");
  icon.setAttribute("stroke-width", "2");
  icon.setAttribute("stroke-linecap", "round");
  icon.setAttribute("stroke-linejoin", "round");
  icon.setAttribute("aria-hidden", "true");
  const iconClass = doc.createAttribute("class");
  iconClass.value = styles.skillTokenIcon;
  icon.setAttributeNode(iconClass);
  const path = doc.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute(
    "d",
    "M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z",
  );
  icon.appendChild(path);
  const label = doc.createElement("span");
  label.className = styles.skillTokenName;
  label.textContent = name;
  span.appendChild(icon);
  span.appendChild(label);
  return span;
}

/**
 * 光标处的文本坐标。v2 修复（空输入框 `/` 不触发）：空白编辑器里没有任何
 * 文本子节点，光标的锚点是编辑器元素本身（offset 指向子节点边界）——此前
 * 只认文本节点锚点，元素锚点一律返回 null，导致 caretAtTokenBoundary 误判
 * false、空白输入框的首个 `/` 不触发。现在元素锚点解析为「文本坐标 + 边界」：
 * node 为 null 表示光标不在任何文本节点内（空编辑器 / 紧邻技能节点的边界），
 * 此时按分词边界处理。
 */
function resolveCaret(
  doc: Document,
  root: HTMLElement,
): { node: Text | null; offset: number } | null {
  const selection = doc.getSelection();
  if (!selection || selection.rangeCount === 0 || !selection.isCollapsed) {
    return null;
  }
  const anchor = selection.anchorNode;
  if (!anchor || !root.contains(anchor)) {
    return null;
  }
  if (anchor instanceof Text) {
    return { node: anchor, offset: selection.anchorOffset };
  }
  // 元素锚点：编辑器无子节点（空态）或锚在子节点边界上
  const children = anchor.childNodes;
  if (children.length === 0) {
    return { node: null, offset: 0 };
  }
  if (selection.anchorOffset < children.length) {
    const next = children[selection.anchorOffset];
    return next instanceof Text
      ? { node: next, offset: 0 }
      : { node: null, offset: selection.anchorOffset };
  }
  const last = children[children.length - 1];
  return last instanceof Text
    ? { node: last, offset: last.data.length }
    : { node: null, offset: children.length };
}

interface CaretText {
  /** 光标所在文本节点；null = 不在文本节点内（空编辑器 / 技能节点边界）。 */
  node: Text | null;
  offset: number;
  /** 光标前的分词文本（跨文本节点回溯，不含空白；技能节点是分词边界）。 */
  token: string;
  /** 分词起点坐标（与 node / offset 同一文本节点时才可直接编辑）。 */
  tokenNode: Text | null;
  tokenOffset: number;
}

/**
 * 从光标向前回溯当前分词的起点：在当前文本节点内向前扫到空白；扫到节点
 * 起点时若前一个相邻文本节点以非空白结尾（技能节点删除后留下的分裂节点），
 * 分词延续到该节点继续扫。空白 / 技能节点 / 文档起点都是分词边界，因此
 * 分词永不跨越空白。跨节点的分词无法整词编辑（deleteSlashToken /
 * replaceTokenWithSkill 只处理同节点情形），实际编辑路径中相邻文本节点
 * 会被 normalize 合并，该场景几乎不出现。
 */
function caretToken(doc: Document, root: HTMLElement): CaretText | null {
  const pos = resolveCaret(doc, root);
  if (!pos) {
    return null;
  }
  if (pos.node === null) {
    // 空编辑器 / 技能节点边界：无分词
    return { node: null, offset: pos.offset, token: "", tokenNode: null, tokenOffset: 0 };
  }
  let startNode: Text = pos.node;
  let startOffset = pos.offset;
  for (;;) {
    const data = startNode.data;
    let index = startOffset;
    while (index > 0 && !/\s/.test(data[index - 1])) {
      index -= 1;
    }
    if (index > 0) {
      startOffset = index;
      break;
    }
    // 扫到节点起点：看前一个相邻文本节点是否以非空白结尾
    const prev = startNode.previousSibling;
    if (prev instanceof Text && prev.data.length > 0 && !/\s$/.test(prev.data)) {
      startNode = prev;
      startOffset = prev.data.length;
      continue;
    }
    startOffset = 0;
    break;
  }
  const token =
    startNode === pos.node
      ? pos.node.data.slice(startOffset, pos.offset)
      : startNode.data.slice(startOffset) + pos.node.data.slice(0, pos.offset);
  return {
    node: pos.node,
    offset: pos.offset,
    token,
    tokenNode: startNode,
    tokenOffset: startOffset,
  };
}

export const ComposerInput = forwardRef<ComposerInputHandle, ComposerInputProps>(
  function ComposerInput(
    {
      value,
      skillNames,
      placeholder,
      menuOpen,
      activeDescendant,
      onChange,
      onKeyDown,
      onSlashToken,
      onFocus,
      onBlur,
      onPickFiles,
      ariaLabel = "Message",
    },
    ref,
  ) {
    const editorRef = useRef<HTMLDivElement>(null);
    const thumbRef = useRef<HTMLDivElement>(null);
    const fadeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
    const dragging = useRef<{ startY: number; startScrollTop: number } | null>(null);
    const composing = useRef(false);
    // 组合期内按下的 ⇧⏎（Issue #74）：第一次按键浏览器默认行为只提交候选词
    // 不换行，用户被迫按两次——记下标记，组合结束时补插换行
    const pendingNewline = useRef(false);
    // 本地最近一次序列化结果：外部 value 与之相同 = 自己编辑的回声，跳过重建
    const localText = useRef("");
    const [thumbVisible, setThumbVisible] = useState(false);
    const [hovering, setHovering] = useState(false);

    const sync = () => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      const text = serializeComposerText(el);
      el.dataset.empty = String(text === "");
      localText.current = text;
      onChange(text);
    };

    /** 光标所在 "/分词" 上下文变化时上报父层（弹层过滤词与开关依据）。 */
    const emitSlashToken = () => {
      if (!menuOpen) {
        return;
      }
      const ctx = caretToken(document, editorRef.current!);
      const token = ctx?.token ?? "";
      const slash = /^\/(\S*)$/.exec(token);
      onSlashToken(slash ? slash[1] : null);
    };

    /** 全量重建（仅外部变化路径）：清空子树后按纯文本 + 命中分词重建。 */
    const rebuild = (text: string) => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      const desired = scanSkillTokens(text, skillNames);
      const currentChips = Array.from(el.querySelectorAll("[data-skill]")).map(
        (node) => node.getAttribute("data-skill"),
      );
      const chipsUnchanged =
        serializeComposerText(el) === text &&
        currentChips.length === desired.length &&
        desired.every((span, index) => currentChips[index] === span.name);
      if (chipsUnchanged) {
        return;
      }
      el.textContent = "";
      let cursor = 0;
      const doc = el.ownerDocument;
      for (const span of desired) {
        if (span.start > cursor) {
          el.appendChild(doc.createTextNode(text.slice(cursor, span.start)));
        }
        el.appendChild(createSkillNode(doc, styles as unknown as Record<string, string>, span.name));
        cursor = span.end;
      }
      if (cursor < text.length) {
        el.appendChild(doc.createTextNode(text.slice(cursor)));
      }
      el.dataset.empty = String(text === "");
      localText.current = text;
    };

    // 重建只由外部变化驱动：value（发送清空 / 队列回填 / 切页签）与 skillNames
    // （provider 命中面变化）。rebuild 为每次渲染重建的普通函数（React Compiler
    // 约束），依赖数组刻意只列这两个外部驱动源。
    useLayoutEffect(() => {
      if (value === localText.current) {
        return;
      }
      rebuild(value);
      // eslint-disable-next-line react-hooks/exhaustive-deps -- rebuild 每渲染重建，只随外部驱动源重建
    }, [value, skillNames]);

    // ---------- 自动长高 + 浮动拇指（v1 逻辑原样迁移，测量对象改为编辑器） ----------
    const syncThumb = () => {
      const el = editorRef.current;
      const thumb = thumbRef.current;
      if (!el || !thumb) {
        return;
      }
      if (el.scrollHeight <= el.clientHeight) {
        thumb.style.display = "none";
        return;
      }
      thumb.style.display = "block";
      const trackHeight = el.clientHeight - 4;
      const ratio = el.clientHeight / el.scrollHeight;
      const thumbHeight = Math.max(24, trackHeight * ratio);
      const maxScroll = el.scrollHeight - el.clientHeight;
      const top = 2 + (el.scrollTop / maxScroll) * (trackHeight - thumbHeight);
      thumb.style.height = `${thumbHeight}px`;
      thumb.style.top = `${top}px`;
    };

    const revealThumb = () => {
      if (fadeTimer.current) {
        clearTimeout(fadeTimer.current);
      }
      setThumbVisible(true);
      fadeTimer.current = setTimeout(() => setThumbVisible(false), 1000);
    };

    useLayoutEffect(() => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      el.style.height = "0";
      const computed = window.getComputedStyle(el);
      const lineHeight = Number.parseFloat(computed.lineHeight);
      const padY =
        Number.parseFloat(computed.paddingTop) + Number.parseFloat(computed.paddingBottom) || 0;
      const lh = Number.isFinite(lineHeight) ? lineHeight : 19.5;
      el.style.height = `${Math.max(
        inputMinHeight(lh, padY),
        Math.min(el.scrollHeight, inputMaxHeight(lh, padY)),
      )}px`;
      syncThumb();
    }, [value]);

    useLayoutEffect(() => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      syncThumb();
      const observer = new ResizeObserver(syncThumb);
      observer.observe(el);
      document.fonts?.ready.then(syncThumb).catch(() => undefined);
      return () => observer.disconnect();
    }, []);

    // ---------- 光标辅助 ----------

    /** 返回插入的文本节点（未插入时 undefined），供换行后的下一帧补设光标用。 */
    const insertTextAtCaret = (text: string): Text | undefined => {
      const el = editorRef.current;
      if (!el) {
        return undefined;
      }
      const selection = document.getSelection();
      if (!selection || selection.rangeCount === 0) {
        return undefined;
      }
      const range = selection.getRangeAt(0);
      const node = el.ownerDocument.createTextNode(text);
      range.deleteContents();
      range.insertNode(node);
      range.setStartAfter(node);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
      return node;
    };

    /**
     * 换行插入后在下一帧补设一次光标（Issue #103）：输入法组合结束后的一个
     * 短时间窗口内，同步设置的光标会被 Chrome 的组合后选区恢复覆盖——换行符
     * 已插入 DOM，但光标停在换行前，用户看到"没反应"被迫按第二次。下一帧
     * 补设发生在恢复处理完成之后；正常场景光标本就在正确位置，补设幂等。
     */
    const settleCaretAfter = (node: Text) => {
      requestAnimationFrame(() => {
        const selection = document.getSelection();
        // 插入后到下一帧之间编辑器可能被整体重建（发送清空等），节点已脱离
        // 文档时不再补设
        if (!selection || !node.isConnected) {
          return;
        }
        const range = node.ownerDocument.createRange();
        range.setStartAfter(node);
        range.collapse(true);
        selection.removeAllRanges();
        selection.addRange(range);
      });
    };

    /**
     * 在光标处插入换行（Issue #103 根因修复，取代直接调用 insertTextAtCaret）：
     * 必须走浏览器编辑管线 execCommand——它经过 beforeinput/input 事件链，光标
     * 与浏览器内部编辑状态由浏览器自己维护。此前用 Range API 插入只改了 DOM，
     * Chrome 内部编辑状态不知道这次插入：光标被拉回换行前（用户被迫按第二次），
     * 换行还会被随后的输入法组合当作可覆盖内容吞掉（真机取证：两个换行 "\n\n"
     * 在组合开始瞬间变 "\nq"）。
     *
     * 具体命令用 insertLineBreak 而不是 insertText "\n"（Issue #117）：真机实验
     * 证实 Chrome 会把 insertText 插入的 "\n" 转换成 div 段落块，而序列化器按
     * 文本形态取值，块边界不计换行，发送文本里所有手打换行全部丢失（表现为用户
     * 消息的 markdown 列表被压成一行）。insertLineBreak 是浏览器原生 ⇧⏎ 命令
     * （inputType 即 insertLineBreak），同样走编辑管线，但在 pre-wrap 编辑器里
     * 插入的是 "\n" 文本节点（行内位置）或 <br>（部分浏览器），序列化天然保留；
     * 行末插入时浏览器会多补一个占位换行渲染空行，发送前 trim 会去掉，无影响。
     * execCommand 虽标记废弃，但 insertLineBreak 在 Chromium / WebKit / Gecko
     * 均可用。不可用（返回 false 或未实现）时回退 Range 插入并下一帧补设光标。
     */
    const insertNewlineAtCaret = (): boolean => {
      const el = editorRef.current;
      if (!el) {
        return false;
      }
      try {
        if (document.execCommand("insertLineBreak")) {
          // execCommand 触发 input 事件会走 handleInput → sync，这里无需
          // 再手动同步；光标由浏览器维护，无需补设
          return true;
        }
      } catch {
        // jsdom / 未实现 execCommand 的环境走 Range 回退
      }
      const node = insertTextAtCaret("\n");
      if (node) {
        settleCaretAfter(node);
        return true;
      }
      return false;
    };

    /** 手打的分词刚好整词命中清单时（敲下空格的瞬间）就地转为行内节点。 */
    const chipifyTokenBeforeCaret = () => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      const ctx = caretToken(document, el);
      if (!ctx || ctx.node === null) {
        return;
      }
      // 光标前一个字符是刚敲的空格；空格之前的分词才是候选
      const beforeSpace = ctx.node.data.slice(0, ctx.offset - 1);
      const match = /\/(\S+)$/.exec(beforeSpace);
      if (!match || !skillNames.has(match[1])) {
        return;
      }
      const startOffset = ctx.offset - 1 - match[0].length;
      const selection = document.getSelection();
      if (!selection || selection.rangeCount === 0) {
        return;
      }
      const range = selection.getRangeAt(0);
      range.setStart(ctx.node, startOffset);
      range.setEnd(ctx.node, ctx.offset - 1);
      range.deleteContents();
      const chip = createSkillNode(el.ownerDocument, styles as unknown as Record<string, string>, match[1]);
      range.insertNode(chip);
      range.setStartAfter(chip);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
    };

    // ---------- 事件 ----------

    const handleInput = (event: React.FormEvent<HTMLDivElement>) => {
      if (composing.current || (event.nativeEvent as InputEvent).isComposing) {
        return;
      }
      chipifyTokenBeforeCaret();
      sync();
      emitSlashToken();
    };

    const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
      onKeyDown(event);
      if (event.defaultPrevented) {
        return;
      }
      // 组合是否仍在进行（Issue #103 复测返工）：以组件内随 compositionstart/end
      // 维护的组合状态引用 + 事件自带 isComposing 两个信号为准。刻意不看
      // keyCode 229——它只表示"该按键曾被输入法处理"，不表示组合仍在进行：
      // 系统拼音按 Shift 切中英模式会强制结束组合（compositionend 先于 Enter
      // keydown 到达）、Safari 提交键的 keydown 也在 compositionend 之后且带着
      // 229，这些形态下组合实际已结束，若凭 229 判成组合期，会记补插标记去等
      // 一个已经触发过、不会再来的 compositionend——第一次 ⇧⏎ 落空，用户被迫
      // 按第二次。Enter 不可能是组合首键，不存在"组合刚开始、引用未置位"的
      // Enter 场景，两信号足够。
      const inComposition = composing.current || event.nativeEvent.isComposing;
      // Enter 提交键判定不能只看 key：macOS Chrome 组合期 keydown 的 key 可能
      // 报 "Process" 而非 "Enter"（Google Issue Tracker 462227034），用 code / keyCode 补充
      const isEnterKey =
        event.key === "Enter" || event.code === "Enter" || event.keyCode === 13;
      // ⇧⏎ 换行（纯文本 "\n" 节点，pre-wrap 渲染）；⏎ 发送由父层路由处理
      if (isEnterKey && event.shiftKey && !inComposition) {
        event.preventDefault();
        if (!insertNewlineAtCaret()) {
          return;
        }
        sync();
      } else if (isEnterKey && event.shiftKey) {
        // 组合仍在进行：不拦截，让浏览器默认行为提交候选词，组合结束后补插
        // 换行（Issue #74 / #103：否则中文输入法下第一次 ⇧⏎ 只上屏不换行）
        pendingNewline.current = true;
      }
    };

    const handlePaste = (event: React.ClipboardEvent<HTMLDivElement>) => {
      const clipboard = event.clipboardData;
      const files = Array.from(clipboard?.files ?? []);
      if (files.length > 0) {
        event.preventDefault();
        onPickFiles?.(files);
        return;
      }
      const text = clipboard?.getData("text/plain") ?? "";
      if (!text) {
        return;
      }
      // 只收纯文本：拦截富文本 HTML，防止外部样式污染输入框子树
      event.preventDefault();
      insertTextAtCaret(text);
      chipifyAll();
      sync();
      emitSlashToken();
    };

    const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
      const files = Array.from(event.dataTransfer?.files ?? []);
      event.preventDefault();
      if (files.length > 0) {
        onPickFiles?.(files);
        return;
      }
      const text = event.dataTransfer?.getData("text/plain") ?? "";
      if (text) {
        insertTextAtCaret(text);
        chipifyAll();
        sync();
      }
    };

    /** 对编辑器内所有文本节点做命中分词 → 行内节点（粘贴 / 拖放纯文本后调用）。 */
    const chipifyAll = () => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      const textNodes: Text[] = [];
      const walk = (node: Node) => {
        if (node.nodeType === Node.TEXT_NODE) {
          if ((node.textContent ?? "").includes("/")) {
            textNodes.push(node as Text);
          }
          return;
        }
        if (node instanceof Element && node.hasAttribute("data-skill")) {
          return;
        }
        node.childNodes.forEach(walk);
      };
      el.childNodes.forEach(walk);
      for (const node of textNodes) {
        const matches = scanSkillTokens(node.data, skillNames);
        for (let index = matches.length - 1; index >= 0; index -= 1) {
          const span = matches[index];
          const range = el.ownerDocument.createRange();
          range.setStart(node, span.start);
          range.setEnd(node, span.end);
          range.deleteContents();
          range.insertNode(createSkillNode(el.ownerDocument, styles as unknown as Record<string, string>, span.name));
        }
      }
      el.normalize();
    };

    // 弹层打开期间光标 / 选区变化都要上报过滤词（点击、方向键移出分词即收起）
    useLayoutEffect(() => {
      if (!menuOpen) {
        return;
      }
      const onSelectionChange = () => emitSlashToken();
      document.addEventListener("selectionchange", onSelectionChange);
      return () => document.removeEventListener("selectionchange", onSelectionChange);
      // eslint-disable-next-line react-hooks/exhaustive-deps -- menuOpen 变化时重挂
    }, [menuOpen]);

    useImperativeHandle(
      ref,
      (): ComposerInputHandle => ({
        focus() {
          editorRef.current?.focus();
        },
        caretToEnd() {
          const el = editorRef.current;
          if (!el) {
            return;
          }
          el.focus();
          const selection = document.getSelection();
          const range = document.createRange();
          range.selectNodeContents(el);
          range.collapse(false);
          selection?.removeAllRanges();
          selection?.addRange(range);
        },
        caretAtTokenBoundary() {
          const el = editorRef.current;
          if (!el) {
            return false;
          }
          const pos = resolveCaret(document, el);
          if (!pos) {
            return false;
          }
          // 空编辑器 / 紧邻技能节点的边界：光标不在文本节点内 = 分词边界
          // （v2 修复：此前只认文本节点锚点，空白输入框的首个 `/` 因此不触发）
          if (pos.node === null) {
            return true;
          }
          if (pos.offset === 0) {
            const prev = pos.node.previousSibling;
            if (!prev || isSkillNode(prev)) {
              return true;
            }
            return /\s$/.test(prev.textContent ?? "");
          }
          return /\s/.test(pos.node.data[pos.offset - 1] ?? " ");
        },
        slashTokenQuery() {
          const ctx = caretToken(document, editorRef.current!);
          if (!ctx) {
            return null;
          }
          const slash = /^\/(\S*)$/.exec(ctx.token);
          return slash ? slash[1] : null;
        },
        deleteSlashToken() {
          const ctx = caretToken(document, editorRef.current!);
          if (!ctx || !ctx.node || !ctx.token.startsWith("/")) {
            return;
          }
          const selection = document.getSelection();
          if (!selection || selection.rangeCount === 0) {
            return;
          }
          const range = selection.getRangeAt(0);
          const tokenStartOffset = ctx.offset - ctx.token.length;
          if (tokenStartOffset < 0 || ctx.node !== ctx.tokenNode) {
            // 分词跨相邻文本节点的场景（技能节点删除后未合并）暂不处理，只删同节点部分
            return;
          }
          range.setStart(ctx.node, tokenStartOffset);
          range.setEnd(ctx.node, ctx.offset);
          range.deleteContents();
          sync();
          emitSlashToken();
        },
        replaceTokenWithSkill(name) {
          const el = editorRef.current;
          if (!el) {
            return;
          }
          const ctx = caretToken(document, el);
          if (!ctx || ctx.node === null || ctx.tokenNode === null) {
            // 空编辑器 / 节点边界：无分词可替换
            return;
          }
          const selection = document.getSelection();
          if (!selection || selection.rangeCount === 0) {
            return;
          }
          const range = selection.getRangeAt(0);
          const tokenStartOffset = ctx.offset - ctx.token.length;
          if (tokenStartOffset < 0 || ctx.node !== ctx.tokenNode) {
            return;
          }
          // 光标后字符在删除前取样（删除后偏移失效）：已是空白则不再补尾随空格
          const charAfterToken = ctx.node.data[ctx.offset] ?? "";
          range.setStart(ctx.tokenNode, tokenStartOffset);
          range.setEnd(ctx.node, ctx.offset);
          range.deleteContents();
          const chip = createSkillNode(el.ownerDocument, styles as unknown as Record<string, string>, name);
          range.insertNode(chip);
          if (!/\s/.test(charAfterToken)) {
            const space = el.ownerDocument.createTextNode(" ");
            range.setStartAfter(chip);
            range.insertNode(space);
            range.setStartAfter(space);
          }
          range.collapse(true);
          selection.removeAllRanges();
          selection.addRange(range);
          // 合并相邻文本节点（Issue #104）：insertNode 会把光标两侧的文本分裂成
          // 相邻文本节点，光标正落在两个节点的交界处，输入法在此建立组合时首个
          // 字符可能被强制以普通文本直接落入输入框、不进候选。normalize 收拢成
          // 单一文本节点后，把光标重设到技能节点后第一个字符（空格）之后——
          // 与原位置等价，但已在单一节点内部
          el.normalize();
          const afterChip = chip.nextSibling;
          if (afterChip instanceof Text) {
            range.setStart(afterChip, Math.min(1, afterChip.data.length));
            range.collapse(true);
            selection.removeAllRanges();
            selection.addRange(range);
          }
          sync();
        },
      }),
      // eslint-disable-next-line react-hooks/exhaustive-deps -- handle 只依赖 ref 与回调
      [skillNames, onChange, onSlashToken],
    );

    return (
      <div
        className={styles.inputScroll}
        onMouseEnter={() => setHovering(true)}
        onMouseLeave={() => setHovering(false)}
      >
        <div
          ref={editorRef}
          className={`${styles.input} ${styles.editor} overlay-scroll`}
          contentEditable
          suppressContentEditableWarning
          role="textbox"
          aria-multiline="true"
          aria-label={ariaLabel}
          data-composer-input="true"
          data-placeholder={placeholder}
          data-empty="true"
          aria-activedescendant={menuOpen ? activeDescendant : undefined}
          onInput={handleInput}
          onKeyDown={handleKeyDown}
          onPaste={handlePaste}
          onDrop={handleDrop}
          onCompositionStart={() => {
            composing.current = true;
            // 新组合开始时清掉上一次组合遗留的补插标记（Issue #103 附带发现：
            // 组合期 ⇧⏎ 置位后若 compositionend 丢失，标记残留到下一次组合
            // 结束会在错误位置误插换行）
            pendingNewline.current = false;
          }}
          onCompositionEnd={() => {
            composing.current = false;
            chipifyTokenBeforeCaret();
            // 组合期内按过 ⇧⏎ → 候选提交后补插换行（Issue #74 / #103）。
            // 同样走 execCommand 编辑管线插入，避免 Range 插入与浏览器内部
            // 编辑状态脱节（光标被拉回 / 换行被后续组合吞掉）
            if (pendingNewline.current) {
              pendingNewline.current = false;
              insertNewlineAtCaret();
            }
            sync();
            emitSlashToken();
          }}
          onScroll={() => {
            syncThumb();
            revealThumb();
          }}
          onFocus={() => {
            onFocus();
            emitSlashToken();
          }}
          onBlur={() => {
            onBlur();
          }}
        />
        <div
          ref={thumbRef}
          className={`${styles.inputThumb} ${thumbVisible || hovering ? "" : styles.thumbHidden}`}
          onPointerDown={(event) => {
            const el = editorRef.current;
            if (!el) {
              return;
            }
            event.preventDefault();
            dragging.current = { startY: event.clientY, startScrollTop: el.scrollTop };
            thumbRef.current?.classList.add(styles.dragging);
            event.currentTarget.setPointerCapture(event.pointerId);
          }}
          onPointerMove={(event) => {
            const el = editorRef.current;
            if (!el || !dragging.current) {
              return;
            }
            const trackHeight = el.clientHeight - 4;
            const ratio = el.clientHeight / el.scrollHeight;
            const thumbHeight = Math.max(24, trackHeight * ratio);
            const delta = event.clientY - dragging.current.startY;
            const maxScroll = el.scrollHeight - el.clientHeight;
            el.scrollTop =
              dragging.current.startScrollTop + (delta / (trackHeight - thumbHeight)) * maxScroll;
          }}
          onPointerUp={(event) => {
            dragging.current = null;
            thumbRef.current?.classList.remove(styles.dragging);
            event.currentTarget.releasePointerCapture(event.pointerId);
          }}
        />
      </div>
    );
  },
);
