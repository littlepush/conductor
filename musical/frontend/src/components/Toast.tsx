import { Icon } from "./icons";
import { useToastStore, type ToastItem } from "./toastStore";
import styles from "./Toast.module.css";

// 复制轻提示视口（右下角浮层组）。pinned 项供 fixture 态静态复刻设计稿
// （S2.2 的 "✓ copied"），不参与自动消退；运行态提示走 showToast()。

function ToastView({ item }: { item: ToastItem }) {
  const phaseClass = item.phase === "enter" ? styles.toastEnter : item.phase === "leave" ? styles.toastLeave : "";
  return (
    <div
      className={`${styles.toast} ${phaseClass}`}
      role="status"
      data-toast={item.pinned ? "pinned" : "live"}
    >
      <span className={styles.check}>
        <Icon name="check" size={12} />
      </span>
      <span className={styles.text}>{item.text}</span>
    </div>
  );
}

/** 右下角复制轻提示浮层组；pinned 为固定提示文案（fixture 静态复刻用，可空）。 */
export function ToastViewport({ pinned = null }: { pinned?: string | null }) {
  const items = useToastStore((s) => s.items);
  return (
    <div className={styles.viewport} data-layout="toast-viewport">
      {pinned !== null && <ToastView item={{ id: -1, text: pinned, phase: "in", pinned: true }} />}
      {items.map((item) => (
        <ToastView key={item.id} item={item} />
      ))}
    </div>
  );
}
