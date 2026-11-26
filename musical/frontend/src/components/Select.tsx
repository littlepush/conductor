import { useEffect, useRef, useState } from "react";

import { Icon } from "./icons";
import { MENU_PANEL_MAX_HEIGHT } from "./menuPanel";
import styles from "./Select.module.css";





export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;

  group?: string;

  hint?: string;

  groupNote?: string;
}


export const SELECT_PANEL_MAX_HEIGHT = MENU_PANEL_MAX_HEIGHT;

interface SelectProps {
  value: string | null;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;

  prefix?: React.ReactNode;

  forceFocus?: boolean;
  /** Open above the field inside a short scroll viewport such as a modal wizard. */
  forceDropUp?: boolean;

  className?: string;
  style?: React.CSSProperties;
}

export function Select({
  value,
  options,
  onChange,
  disabled = false,
  placeholder,
  prefix,
  forceFocus = false,
  forceDropUp = false,
  className,
  style,
}: SelectProps) {
  const [open, setOpen] = useState(false);
  const [dropUp, setDropUp] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const fieldRef = useRef<HTMLDivElement>(null);


  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);



  useEffect(() => {
    if (!open) return;
    const rect = fieldRef.current?.getBoundingClientRect();
    if (!rect) return;


    const groupHeads = new Set(
      options.map((o) => o.group).filter((g) => g !== undefined),
    ).size;
    const estimate = Math.min(
      options.length * 26 + groupHeads * 20 + 16,
      SELECT_PANEL_MAX_HEIGHT,
    );
    setDropUp(rect.bottom + estimate > window.innerHeight);
  }, [open, options]);

  const current = options.find((o) => o.value === value) ?? null;
  // An empty option list has nothing to pick: render disabled instead of an
  // openable empty panel (Issue #209), so placeholder-only fields (a provider
  // without agents / thought levels / models) cannot be clicked open.
  const effectivelyDisabled = disabled || options.length === 0;
  const fieldClasses = [
    styles.field,
    open || forceFocus ? styles.focus : "",
    effectivelyDisabled ? styles.disabled : "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div
      ref={rootRef}
      className={className}
      style={{ position: "relative", ...style }}
    >
      <div
        ref={fieldRef}
        className={fieldClasses}
        role="combobox"
        aria-expanded={open}
        aria-disabled={effectivelyDisabled}
        onClick={() => {
          if (!effectivelyDisabled) setOpen((v) => !v);
        }}
      >
        <span
          className={`${styles.value} ${current ? "" : styles.placeholder}`}
        >
          {prefix}
          {current ? current.label : (placeholder ?? "—")}
        </span>
        <Icon name="chevron-down" size={11} />
      </div>
      {open && (
        <div
          className={`${styles.panel} overlay-scroll ${dropUp || forceDropUp ? styles.panelUp : ""}`}
          role="listbox"
        >
          {options.map((option, index) => {
            const selected = option.value === value;
            const itemClasses = [
              styles.item,
              selected ? styles.selected : "",
              option.disabled ? styles.disabled : "",
            ]
              .filter(Boolean)
              .join(" ");

            const showGroup =
              option.group !== undefined &&
              options[index - 1]?.group !== option.group;
            return (
              <div key={option.value}>
                {showGroup && (
                  <div className={styles.groupHead} role="presentation">
                    <span className={styles.groupName}>{option.group}</span>
                    {option.groupNote && (
                      <span className={styles.groupNote}>
                        {option.groupNote}
                      </span>
                    )}
                    <span className={styles.groupSpacer} />
                  </div>
                )}
                <div
                  role="option"
                  aria-selected={selected}
                  aria-disabled={option.disabled}
                  className={itemClasses}

                  title={option.label}
                  onClick={() => {
                    if (option.disabled) return;
                    onChange(option.value);
                    setOpen(false);
                  }}
                >
                  <span className={styles.itemLabel}>{option.label}</span>
                  {option.hint && (
                    <span className={styles.itemHint}>{option.hint}</span>
                  )}
                  {selected && <Icon name="check" size={10} />}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
