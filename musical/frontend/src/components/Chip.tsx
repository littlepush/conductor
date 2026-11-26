import styles from "./Chip.module.css";

import { Icon } from "./icons";








interface ChipProps {
  label: string;
  selected?: boolean;
  disabled?: boolean;
  dot?: "ok" | "err" | "none";
  onClick?: () => void;

  onRemove?: () => void;
  className?: string;
}

export function Chip({ label, selected = false, disabled = false, dot = "none", onClick, onRemove, className }: ChipProps) {
  const classes = [styles.chip, selected ? styles.selected : "", disabled ? styles.disabled : "", className ?? ""]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={classes} disabled={disabled} aria-pressed={selected} onClick={onClick}>
      <span className={`${styles.dot} ${styles[dot]}`} />
      {label}
      {selected && onRemove && !disabled && (
        <span
          className={styles.remove}
          title="remove"
          onClick={(event) => {
            event.stopPropagation();
            onRemove();
          }}
        >
          <Icon name="x" size={9} />
        </span>
      )}
    </button>
  );
}
