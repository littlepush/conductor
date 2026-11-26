import styles from "./Tabs.module.css";



export interface TabItem {
  key: string;
  label: string;
}

interface TabsProps {
  tabs: TabItem[];
  active: string;
  onChange: (key: string) => void;
  className?: string;

  fill?: boolean;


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
