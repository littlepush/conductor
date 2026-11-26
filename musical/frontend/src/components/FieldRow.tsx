import { Icon } from "./icons";
import styles from "./FieldRow.module.css";




interface FieldRowProps {
  label: string;
  value: string;
  className?: string;
}

export function FieldRow({ label, value, className }: FieldRowProps) {
  return (
    <div className={`${styles.row} ${className ?? ""}`}>
      <span className={`text-field-label ${styles.label}`}>{label}</span>
      <div className={styles.box}>
        <span className={styles.value}>{value}</span>
        <span style={{ color: "var(--text-dim)", display: "inline-flex" }}>
          <Icon name="chevron-down" size={10} />
        </span>
      </div>
    </div>
  );
}
