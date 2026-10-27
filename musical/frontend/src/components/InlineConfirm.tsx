import { Icon } from "./icons";
import styles from "./InlineConfirm.module.css";

// 行内危险确认（S0.3）。点了危险图标按钮后原地变成小确认框：
// 「删除？ 是 / 否」，点是才执行，点否或点外部取消。

interface InlineConfirmProps {
  label: string;
  onYes: () => void;
  onNo: () => void;
  className?: string;
}

export function InlineConfirm({ label, onYes, onNo, className }: InlineConfirmProps) {
  return (
    <span className={`${styles.confirm} ${className ?? ""}`} role="alertdialog" aria-label={label}>
      <Icon name="trash-2" size={12} />
      <span className={styles.text}>{label}</span>
      <button type="button" className={styles.yes} onClick={onYes} autoFocus>
        是
      </button>
      <button type="button" className={styles.no} onClick={onNo}>
        否
      </button>
    </span>
  );
}
