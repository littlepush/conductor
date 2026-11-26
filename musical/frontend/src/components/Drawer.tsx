import { useRef } from "react";
import type { ReactNode } from "react";

import styles from "./Drawer.module.css";







interface DrawerProps {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  width?: number;
  className?: string;

  onWidthDrag?: (width: number) => void;

  onResizeEnd?: () => void;
  minWidth?: number;
  maxWidth?: number;
}

export function Drawer({
  open,
  onClose,
  children,
  width = 720,
  className,
  onWidthDrag,
  onResizeEnd,
  minWidth = 480,
  maxWidth = 1100,
}: DrawerProps) {
  const dragRef = useRef<{ startX: number; startWidth: number } | null>(null);

  if (!open) return null;

  return (
    <div
      className={styles.scrim}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`${styles.drawer} ${className ?? ""}`} style={{ width }} role="dialog" aria-modal="true">
        {onWidthDrag && (
          <div
            className={styles.resizeHandle}
            aria-label="Resize drawer"
            role="separator"
            onPointerDown={(event) => {
              event.preventDefault();
              dragRef.current = { startX: event.clientX, startWidth: width };

              try {
                event.currentTarget.setPointerCapture(event.pointerId);
              } catch {
                // Ignore expected cleanup failures.
              }
            }}
            onPointerMove={(event) => {
              const drag = dragRef.current;
              if (!drag) {
                return;
              }
              const next = Math.min(
                maxWidth,
                Math.max(minWidth, drag.startWidth + (drag.startX - event.clientX)),
              );
              onWidthDrag(next);
            }}
            onPointerUp={(event) => {
              if (!dragRef.current) {
                return;
              }
              dragRef.current = null;
              onResizeEnd?.();
              try {
                event.currentTarget.releasePointerCapture(event.pointerId);
              } catch {
                // Ignore expected cleanup failures.
              }
            }}
          />
        )}
        {children}
      </div>
    </div>
  );
}
