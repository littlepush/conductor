import type { ReactNode } from "react";

import styles from "./Drawer.module.css";

// 抽屉（design-spec.md §一.5：背板用 scrim-soft，区别于弹窗的 scrim）。
// 右侧全高滑入，宽度默认 720（S2.6 文件查看抽屉定稿值）；点背板关闭。

interface DrawerProps {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  width?: number;
  className?: string;
}

export function Drawer({ open, onClose, children, width = 720, className }: DrawerProps) {
  if (!open) return null;

  return (
    <div
      className={styles.scrim}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`${styles.drawer} ${className ?? ""}`} style={{ width }} role="dialog" aria-modal="true">
        {children}
      </div>
    </div>
  );
}
