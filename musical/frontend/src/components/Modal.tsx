import { useEffect } from "react";
import type { ReactNode } from "react";

import { IconButton } from "./IconButton";
import styles from "./Modal.module.css";




interface ModalProps {
  open: boolean;
  onClose: () => void;
  title?: string;

  hint?: string;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;

  footClassName?: string;
}

export function Modal({ open, onClose, title, hint, children, footer, className, footClassName }: ModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className={styles.scrim}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`${styles.modal} ${className ?? ""}`} role="dialog" aria-modal="true">
        <div className={styles.head}>
          <span className={styles.title}>{title ?? ""}</span>
          <span className={styles.headRight}>
            {hint && <span className={styles.hint}>{hint}</span>}
            <IconButton icon="x" size={15} label="Close" onClick={onClose} />
          </span>
        </div>
        <div className={styles.body}>{children}</div>
        {footer && <div className={`${styles.foot} ${footClassName ?? ""}`}>{footer}</div>}
      </div>
    </div>
  );
}
