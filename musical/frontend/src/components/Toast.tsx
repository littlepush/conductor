import { Icon } from "./icons";
import { useToastStore, type ToastItem } from "./toastStore";
import styles from "./Toast.module.css";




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
