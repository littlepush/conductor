import { useEffect, useRef, useState } from "react";

import { Icon } from "./icons";
import { MENU_PANEL_MAX_HEIGHT } from "./menuPanel";
import styles from "./Select.module.css";

// 下拉选择器（S0.3：closed / focus 打开中 / disabled 三态；
// 面板条目 default / hover / selected / disabled 四态）。
// 面板用绝对定位挂在字段盒下方，不挤压布局（design-spec.md §一.5）。

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
  /** 走查批 G17：分组头文字。相邻条目组名相同只渲染一次组头（MODELS 分组下拉）。 */
  group?: string;
  /** 条目右侧的暗色注记（如账户/套餐名，S2.4.1 定稿口径）。 */
  hint?: string;
  /** 组头右侧的条目注记（如 "2 plans"，来自 lib/models buildModelOptions）。 */
  groupNote?: string;
}

// 兼容旧引用：面板最大高度统一走共享常量 MENU_PANEL_MAX_HEIGHT（menuPanel.ts）。
export const SELECT_PANEL_MAX_HEIGHT = MENU_PANEL_MAX_HEIGHT;

interface SelectProps {
  value: string | null;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  placeholder?: string;
  /** 值前面的固定前缀（如 S2 输入区下拉的 PROVICER 标签），随控件盒渲染。 */
  prefix?: React.ReactNode;
  /** 强制 focus 视觉态（accent 描边）：像素对比的 fixture 态复刻设计稿「打开中」形态用。 */
  forceFocus?: boolean;
  /** Open above the field inside a short scroll viewport such as a modal wizard. */
  forceDropUp?: boolean;
  /** 附加到外层容器的类名（flex 布局场景下外层才是布局子项，宽高等分写这里）。 */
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

  // 视口边界检测（Issue #10）：面板默认向下展开；下方空间不足（输入区 /
  // 设置表单底部）时改为向上展开（drop-up），保证条目完整可见
  useEffect(() => {
    if (!open) return;
    const rect = fieldRef.current?.getBoundingClientRect();
    if (!rect) return;
    // 分组头每条约 20px（走查批 G17 MODELS 分组下拉），计入面板高度估算；
    // 面板最高 10 行（SELECT_PANEL_MAX_HEIGHT），超出部分滚动，估算值封顶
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
            // 分组头：相邻条目组名相同只渲染一次（走查批 G17 MODELS 分组下拉）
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
                  /* 长文字截断后悬停可见完整内容（Issue #88） */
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
