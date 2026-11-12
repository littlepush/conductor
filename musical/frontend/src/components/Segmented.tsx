import styles from "./Segmented.module.css";

// 分段选择器（走查批 G12 定稿，S0.3 控件规范新增形态）：
// 一个控件内两段以上的互斥取值（与 Tabs 的「页面级页签」区分——设置表单里的
// 互斥取值项用分段选择器，不用页签）。容器 bg-inset 圆角 ctl、内边距 2，
// 选中段 accent-soft 高亮（S0.3 控件规范口径）。

export interface SegmentedItem {
  key: string;
  label: string;
}

interface SegmentedProps {
  items: SegmentedItem[];
  active: string;
  onChange: (key: string) => void;
  className?: string;
  ariaLabel?: string;
  /** 指定 key 的选项禁用（置灰不可点；鼠标悬停 tooltip 展示原因）。 */
  disabledKeys?: string[];
  /** 禁用原因文案（挂在被禁用选项的 title 上）。 */
  disabledHint?: string;
}

export function Segmented({ items, active, onChange, className, ariaLabel, disabledKeys, disabledHint }: SegmentedProps) {
  const classes = [styles.segmented, className ?? ""].filter(Boolean).join(" ");
  return (
    <div className={classes} role="radiogroup" aria-label={ariaLabel}>
      {items.map((item) => {
        const selected = item.key === active;
        const disabled = disabledKeys?.includes(item.key) ?? false;
        return (
          <button
            key={item.key}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-disabled={disabled || undefined}
            title={disabled ? disabledHint : undefined}
            className={`${styles.segment} ${selected ? styles.active : ""} ${disabled ? styles.segmentDisabled : ""}`}
            onClick={() => {
              if (!disabled) onChange(item.key);
            }}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
