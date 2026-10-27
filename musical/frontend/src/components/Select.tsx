import { useEffect, useRef, useState } from "react";

import { Icon } from "./icons";
import styles from "./Select.module.css";

// 下拉选择器（S0.3：closed / focus 打开中 / disabled 三态；
// 面板条目 default / hover / selected / disabled 四态）。
// 面板用绝对定位挂在字段盒下方，不挤压布局（design-spec.md §一.5）。

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

interface SelectProps {
  value: string | null;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  className?: string;
  style?: React.CSSProperties;
}

export function Select({ value, options, onChange, disabled = false, placeholder, className, style }: SelectProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  // 点击面板外部时关闭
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

  const current = options.find((o) => o.value === value) ?? null;
  const fieldClasses = [
    styles.field,
    open ? styles.focus : "",
    disabled ? styles.disabled : "",
    className ?? "",
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div ref={rootRef} style={{ position: "relative", ...style }}>
      <div
        className={fieldClasses}
        role="combobox"
        aria-expanded={open}
        aria-disabled={disabled}
        onClick={() => {
          if (!disabled) setOpen((v) => !v);
        }}
      >
        <span className={`${styles.value} ${current ? "" : styles.placeholder}`}>
          {current ? current.label : (placeholder ?? "—")}
        </span>
        <Icon name="chevron-down" size={11} />
      </div>
      {open && (
        <div className={styles.panel} role="listbox">
          {options.map((option) => {
            const selected = option.value === value;
            const itemClasses = [
              styles.item,
              selected ? styles.selected : "",
              option.disabled ? styles.disabled : "",
            ]
              .filter(Boolean)
              .join(" ");
            return (
              <div
                key={option.value}
                role="option"
                aria-selected={selected}
                aria-disabled={option.disabled}
                className={itemClasses}
                onClick={() => {
                  if (option.disabled) return;
                  onChange(option.value);
                  setOpen(false);
                }}
              >
                <span className={styles.itemLabel}>{option.label}</span>
                {selected && <Icon name="check" size={10} />}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
