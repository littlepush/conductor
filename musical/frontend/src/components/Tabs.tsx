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
}

export function Tabs({ tabs, active, onChange, className, fill = false }: TabsProps) {
  const classes = [styles.tabs, fill ? styles.fill : "", className ?? ""].filter(Boolean).join(" ");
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
