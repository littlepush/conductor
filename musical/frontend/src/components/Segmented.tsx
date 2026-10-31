import styles from "./Segmented.module.css";

// 分段选择器（走查批 G12 定稿，S0.3 控件规范新增形态）：
// 一个控件内两段以上的互斥取值（与 Tabs 的「页面级页签」区分——密度这类
// 设置项取值用分段选择器，不用页签）。容器 bg-inset 圆角 ctl、内边距 2，
// 选中段 accent-soft 高亮（S3-设置中心 DENSITY 定稿口径）。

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
}

export function Segmented({ items, active, onChange, className, ariaLabel }: SegmentedProps) {
  const classes = [styles.segmented, className ?? ""].filter(Boolean).join(" ");
  return (
    <div className={classes} role="radiogroup" aria-label={ariaLabel}>
      {items.map((item) => {
        const selected = item.key === active;
        return (
          <button
            key={item.key}
            type="button"
            role="radio"
            aria-checked={selected}
            className={`${styles.segment} ${selected ? styles.active : ""}`}
            onClick={() => onChange(item.key)}
          >
            {item.label}
          </button>
        );
      })}
    </div>
  );
}
