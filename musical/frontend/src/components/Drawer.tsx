import { useRef } from "react";
import type { ReactNode } from "react";

import styles from "./Drawer.module.css";

// 抽屉（design-spec.md §一.5：背板用 scrim-soft，区别于弹窗的 scrim）。
// 右侧全高滑入，宽度默认 720（S2.6 文件查看抽屉定稿值）；点背板关闭。
// 可选拖拽调宽（onWidthDrag 时渲染左缘把手，2026-11-03 用户反馈：文件查看抽
// 屉要能左右拖动放大可视区域）：拖动过程持续回调新宽度（已按 min/max 收敛），
// 松手回调 onResizeEnd（持久化时机由调用方定，避免拖动帧频写存储）。

interface DrawerProps {
  open: boolean;
  onClose: () => void;
  children: ReactNode;
  width?: number;
  className?: string;
  /** 提供即渲染左缘拖拽把手：拖动过程持续回调新宽度 */
  onWidthDrag?: (width: number) => void;
  /** 本轮拖拽结束（松手）；持久化等收尾动作在这里做 */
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
              // setPointerCapture 在 jsdom 无实现，测试环境直接派发事件即可
              try {
                event.currentTarget.setPointerCapture(event.pointerId);
              } catch {
                /* 环境不支持时跳过捕获 */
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
                /* 环境不支持时跳过捕获 */
              }
            }}
          />
        )}
        {children}
      </div>
    </div>
  );
}
