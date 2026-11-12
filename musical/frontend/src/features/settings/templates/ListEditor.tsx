import { useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import styles from "./ListEditor.module.css";

// 列表值编辑器（C / List Editor 定稿组件；五种状态见 S3.3.3：静态 / 行悬浮 /
// 点击值进入编辑 / 底部新增行 / 拖拽排序）。复用点：extra_inputs keys、
// format enum values、object fields、路由条件 in / contains_any 的操作数清单。
//
// 行为口径（S3.3.3 定稿图注记）：
// - 点击底部新增行激活输入（accent 描边），⏎ 提交为新行并继续等待下一个，
//   esc 取消；空列表初始只有这一行；
// - 点击值进入编辑（行变输入框，accent 描边），⏎ / 失焦提交，esc 取消，
//   重名校验拒绝（留在编辑态并报错描边）；
// - 点击 × 立即删除该行（无确认；值若被转移条件引用，保存时服务端校验会 400，
//   客户端校验先行提示）；
// - 拖 grip 排序，顺序影响注入顺序（extra_inputs）/ 枚举展示顺序。

interface ListEditorProps {
  values: string[];
  onChange: (next: string[]) => void;
  /** 底部新增行的占位文案。 */
  placeholder?: string;
  /** 行内校验：返回错误文案（非 null）即拒绝提交；缺省只做非空 / 查重。 */
  validate?: (value: string, values: string[]) => string | null;
  ariaLabel?: string;
  // ---- 视觉态强制（仅 DEV 定标截图用，正常交互不需要传） ----
  /** 强制某行悬浮态（HOVER）。 */
  forceHoverIndex?: number | null;
  /** 强制某行进入编辑态（EDITING）；forceEditingValue 可指定框内文本
   * （复刻定稿图的「部分文本 + 光标」形态），缺省取当前值。 */
  forceEditingIndex?: number | null;
  forceEditingValue?: string;
  /** 强制底部新增行激活（ADD）；forceAddText 指定框内文本。 */
  forceAddFocus?: boolean;
  forceAddText?: string;
  /** 强制某行呈现拖拽浮起态（REORDER）。 */
  forceDragIndex?: number | null;
  /** 隐藏底部新增行（S3.3.3 定标壳：DEFAULT / HOVER / EDITING / REORDER
   *  四个区段不画新增行，只有 ADD 区段画）。 */
  hideAddRow?: boolean;
}

/** 拖拽排序的纯函数（DnD 事件与测试共用）：把 from 位置的值挪到 to 位置。 */
export function reorderValues(values: string[], from: number, to: number): string[] {
  if (from === to || from < 0 || to < 0 || from >= values.length || to >= values.length) {
    return values;
  }
  const next = [...values];
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved);
  return next;
}

export function ListEditor({
  values,
  onChange,
  placeholder = "type + ⏎ to add…",
  validate,
  ariaLabel,
  forceHoverIndex = null,
  forceEditingIndex = null,
  forceEditingValue,
  forceAddFocus = false,
  forceAddText,
  forceDragIndex = null,
  hideAddRow = false,
}: ListEditorProps) {
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [editText, setEditText] = useState("");
  const [editError, setEditError] = useState(false);
  const [addOpen, setAddOpen] = useState(false);
  const [addText, setAddText] = useState("");
  const [hoverIndex, setHoverIndex] = useState<number | null>(null);
  const [dragIndex, setDragIndex] = useState<number | null>(null);
  const addInputRef = useRef<HTMLInputElement>(null);

  // 重名 / 自定义校验：返回错误原因（非 null 即拒绝）
  const check = (raw: string, siblings: string[]): string | null => {
    const value = raw.trim();
    if (value === "") return "empty";
    if (siblings.includes(value)) return "duplicate";
    return validate ? validate(value, siblings) : null;
  };

  const commitEdit = (index: number) => {
    const siblings = values.filter((_, i) => i !== index);
    if (check(editText, siblings) !== null) {
      setEditError(true);
      return;
    }
    const next = [...values];
    next[index] = editText.trim();
    onChange(next);
    setEditingIndex(null);
    setEditError(false);
  };

  const commitAdd = () => {
    if (check(addText, values) !== null) {
      setAddText("");
      return;
    }
    onChange([...values, addText.trim()]);
    setAddText("");
    // 规格：提交后继续保持新增态，等待下一个
    addInputRef.current?.focus();
  };

  const closeAdd = () => {
    if (addText.trim() !== "" && check(addText, values) === null) {
      onChange([...values, addText.trim()]);
    }
    setAddOpen(false);
    setAddText("");
  };

  const startEdit = (index: number) => {
    setEditingIndex(index);
    setEditText(values[index]);
    setEditError(false);
  };

  const shownEditing = editingIndex ?? forceEditingIndex;
  const shownEditText = editingIndex !== null ? editText : (forceEditingValue ?? (forceEditingIndex !== null ? values[forceEditingIndex] : ""));
  const shownAddOpen = addOpen || forceAddFocus;
  const shownAddText = addOpen ? addText : (forceAddText ?? "");
  const shownHover = hoverIndex ?? forceHoverIndex;
  const shownDrag = dragIndex ?? forceDragIndex;

  return (
    <div className={styles.editor} aria-label={ariaLabel}>
      {values.map((value, index) => {
        const isEditing = shownEditing === index;
        const isDragged = shownDrag === index;
        const rowClasses = [
          styles.row,
          shownHover === index && !isEditing ? styles.hover : "",
          isEditing ? styles.editing : "",
          isDragged ? styles.dragging : "",
        ]
          .filter(Boolean)
          .join(" ");
        return (
          <div
            key={`${index}-${value}`}
            className={rowClasses}
            onMouseEnter={() => setHoverIndex(index)}
            onMouseLeave={() => setHoverIndex((current) => (current === index ? null : current))}
            onDragOver={(event) => {
              if (dragIndex !== null) event.preventDefault();
            }}
            onDrop={(event) => {
              event.preventDefault();
              if (dragIndex !== null) {
                onChange(reorderValues(values, dragIndex, index));
                setDragIndex(null);
              }
            }}
          >
            <span
              className={styles.grip}
              draggable
              onDragStart={(event) => {
                setDragIndex(index);
                event.dataTransfer.effectAllowed = "move";
              }}
              onDragEnd={() => setDragIndex(null)}
            >
              <Icon name="grip-vertical" size={11} />
            </span>
            {isEditing ? (
              <input
                className={`${styles.input} ${editError ? styles.inputError : ""}`}
                value={shownEditText}
                autoFocus
                onChange={(event) => {
                  // 强制视觉态（editingIndex === null）不接收编辑，但保留光标形态
                  if (editingIndex === null) return;
                  setEditText(event.target.value);
                  setEditError(false);
                }}
                onBlur={() => {
                  if (editingIndex !== null) commitEdit(index);
                }}
                onKeyDown={(event) => {
                  if (editingIndex === null) return;
                  if (event.key === "Enter") {
                    event.preventDefault();
                    commitEdit(index);
                  }
                  if (event.key === "Escape") {
                    setEditingIndex(null);
                    setEditError(false);
                  }
                }}
              />
            ) : (
              <button type="button" className={styles.value} onClick={() => startEdit(index)}>
                {value}
              </button>
            )}
            <button
              type="button"
              className={styles.remove}
              aria-label={`remove ${value}`}
              onClick={() => onChange(values.filter((_, i) => i !== index))}
            >
              <Icon name="x" size={11} />
            </button>
          </div>
        );
      })}
      {!hideAddRow && (
        <div
          className={`${styles.row} ${styles.addRow} ${shownAddOpen ? styles.editing : ""} ${shownAddOpen && !forceAddFocus ? styles.hover : ""}`}
          onClick={() => {
            if (!addOpen) {
              setAddOpen(true);
              // 等 input 挂载后再聚焦
              requestAnimationFrame(() => addInputRef.current?.focus());
            }
          }}
        >
          <span className={styles.grip}>
            <Icon name="plus" size={11} />
          </span>
          {shownAddOpen ? (
            <input
              ref={addInputRef}
              className={styles.input}
              value={shownAddText}
              placeholder={placeholder}
              onChange={(event) => {
                // 强制视觉态（addOpen === false）不接收编辑，但保留光标形态
                if (addOpen) setAddText(event.target.value);
              }}
              onBlur={() => {
                if (addOpen) closeAdd();
              }}
              onKeyDown={(event) => {
                if (!addOpen) return;
                if (event.key === "Enter") {
                  event.preventDefault();
                  commitAdd();
                }
                if (event.key === "Escape") {
                  setAddOpen(false);
                  setAddText("");
                }
              }}
            />
          ) : (
            <span className={styles.addHint}>{placeholder}</span>
          )}
        </div>
      )}
    </div>
  );
}
