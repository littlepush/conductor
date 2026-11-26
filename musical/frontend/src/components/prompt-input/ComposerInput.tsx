



//






//



//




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

  caretToEnd(): void;

  caretAtTokenBoundary(): boolean;

  slashTokenQuery(): string | null;

  deleteSlashToken(): void;

  replaceTokenWithSkill(name: string): void;
}

export interface ComposerInputProps {
  value: string;

  skillNames: Set<string>;
  placeholder: string;

  ariaLabel?: string;

  menuOpen: boolean;
  activeDescendant?: string;

  onChange(text: string): void;

  onKeyDown(event: React.KeyboardEvent<HTMLDivElement>): void;

  onSlashToken(query: string | null): void;
  onFocus(): void;
  onBlur(): void;


  onPickFiles?(files: File[]): void;
}


function isSkillNode(node: Node | null): node is Element {
  return node instanceof Element && node.hasAttribute("data-skill");
}


function isBlockElement(el: Element): boolean {
  return el.tagName === "DIV" || el.tagName === "P";
}














export function serializeComposerText(root: Element): string {
  let out = "";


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

  node: Text | null;
  offset: number;

  token: string;

  tokenNode: Text | null;
  tokenOffset: number;
}









function caretToken(doc: Document, root: HTMLElement): CaretText | null {
  const pos = resolveCaret(doc, root);
  if (!pos) {
    return null;
  }
  if (pos.node === null) {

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


    const pendingNewline = useRef(false);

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


    const emitSlashToken = () => {
      if (!menuOpen) {
        return;
      }
      const ctx = caretToken(document, editorRef.current!);
      const token = ctx?.token ?? "";
      const slash = /^\/(\S*)$/.exec(token);
      onSlashToken(slash ? slash[1] : null);
    };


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




    useLayoutEffect(() => {
      if (value === localText.current) {
        return;
      }
      rebuild(value);

    }, [value, skillNames]);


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







    const settleCaretAfter = (node: Text) => {
      requestAnimationFrame(() => {
        const selection = document.getSelection();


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



















    const insertNewlineAtCaret = (): boolean => {
      const el = editorRef.current;
      if (!el) {
        return false;
      }
      try {
        if (document.execCommand("insertLineBreak")) {


          return true;
        }
      } catch {
        // Ignore expected cleanup failures.
      }
      const node = insertTextAtCaret("\n");
      if (node) {
        settleCaretAfter(node);
        return true;
      }
      return false;
    };


    const chipifyTokenBeforeCaret = () => {
      const el = editorRef.current;
      if (!el) {
        return;
      }
      const ctx = caretToken(document, el);
      if (!ctx || ctx.node === null) {
        return;
      }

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









      const inComposition = composing.current || event.nativeEvent.isComposing;


      const isEnterKey =
        event.key === "Enter" || event.code === "Enter" || event.keyCode === 13;

      if (isEnterKey && event.shiftKey && !inComposition) {
        event.preventDefault();
        if (!insertNewlineAtCaret()) {
          return;
        }
        sync();
      } else if (isEnterKey && event.shiftKey) {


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


    useLayoutEffect(() => {
      if (!menuOpen) {
        return;
      }
      const onSelectionChange = () => emitSlashToken();
      document.addEventListener("selectionchange", onSelectionChange);
      return () => document.removeEventListener("selectionchange", onSelectionChange);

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



            pendingNewline.current = false;
          }}
          onCompositionEnd={() => {
            composing.current = false;
            chipifyTokenBeforeCaret();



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
