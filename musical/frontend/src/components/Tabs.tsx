import styles from "./Tabs.module.css";

// 标签页（S0.3：active / inactive 两态）。用在弹窗页签等位置。

export interface TabItem {
  key: string;
  label: string;
}

interface TabsProps {
  tabs: TabItem[];
  active: string;
  onChange: (key: string) => void;
  className?: string;
  /** 满宽模式：容器拉满父宽、每个页签等分（S1 弹窗页签、S3.1 鉴权三选）。 */
  fill?: boolean;
  /** 紧凑模式：页签水平内边距收窄（S3.3 检查面板四页签在 263px 可用宽内放不下
   *  标准 20px 内边距，第四个页签被裁剪——Issue #76）。 */
  compact?: boolean;
}

export function Tabs({ tabs, active, onChange, className, fill = false, compact = false }: TabsProps) {
  const classes = [styles.tabs, fill ? styles.fill : "", compact ? styles.compact : "", className ?? ""]
    .filter(Boolean)
    .join(" ");
  return (
    <div className={classes} role="tablist">
      {tabs.map((tab) => (
        <button
          key={tab.key}
          type="button"
          role="tab"
          aria-selected={tab.key === active}
          className={`${styles.tab} ${fill ? styles.tabFill : ""} ${tab.key === active ? styles.active : ""}`}
          onClick={() => onChange(tab.key)}
        >
          {tab.label}
        </button>
      ))}
    </div>
  );
}
