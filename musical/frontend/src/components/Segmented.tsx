import styles from "./Segmented.module.css";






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

  disabledKeys?: string[];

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
