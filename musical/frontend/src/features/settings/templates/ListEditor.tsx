import { useRef, useState } from "react";

import { Icon } from "../../../components/icons";
import styles from "./ListEditor.module.css";




//









interface ListEditorProps {
  values: string[];
  onChange: (next: string[]) => void;

  placeholder?: string;

  validate?: (value: string, values: string[]) => string | null;
  ariaLabel?: string;


  forceHoverIndex?: number | null;


  forceEditingIndex?: number | null;
  forceEditingValue?: string;

  forceAddFocus?: boolean;
  forceAddText?: string;

  forceDragIndex?: number | null;


  hideAddRow?: boolean;
}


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
