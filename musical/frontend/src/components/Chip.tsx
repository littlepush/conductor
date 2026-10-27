import styles from "./Chip.module.css";

// chip（S0.3 三态：selected / default / disabled）。
// 用在服务器选择等位置；dot 传 ok / err 显示状态圆点，none 不显示。

interface ChipProps {
  label: string;
  selected?: boolean;
  disabled?: boolean;
  dot?: "ok" | "err" | "none";
  onClick?: () => void;
  className?: string;
}

export function Chip({ label, selected = false, disabled = false, dot = "none", onClick, className }: ChipProps) {
  const classes = [styles.chip, selected ? styles.selected : "", disabled ? styles.disabled : "", className ?? ""]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={classes} disabled={disabled} aria-pressed={selected} onClick={onClick}>
      <span className={`${styles.dot} ${styles[dot]}`} />
      {label}
    </button>
  );
}
