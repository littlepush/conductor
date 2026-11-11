import styles from "./Chip.module.css";

import { Icon } from "./icons";

// chip（S0.3 三态：selected / default / disabled）。
// 用在服务器选择等位置；dot 传 ok / err 显示状态圆点，none 不显示。
// 可选移除标识（Issue #121 第 5 条）：selected 且传入 onRemove 时在行尾渲染
// ×，点 × 只触发移除（阻止冒泡，不触发 chip 主体的 onClick 切换）；主体点击
// 行为保持不变。× 挂在 chip 按钮内部用 span 实现（按钮内不能再嵌套按钮），
// 键盘路径走主体点击切换选择，与既有行为一致。

interface ChipProps {
  label: string;
  selected?: boolean;
  disabled?: boolean;
  dot?: "ok" | "err" | "none";
  onClick?: () => void;
  /** 选中态行尾的 × 移除标识；传入后点 × 触发移除。 */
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
