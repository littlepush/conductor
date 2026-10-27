import { Icon } from "./icons";
import styles from "./FieldRow.module.css";

// 表单项行（C / Field Row 定稿组件，232 × 46）。
// 构成：字段标签 + 值盒（值 + 下拉箭头）。用在设置类表单（S3.3 步骤检查面板等）。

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
