import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import styles from "./Tooltip.module.css";

// 提示：包住任意触发元素，悬停约 400ms 后在上方显示提示文字。

interface TooltipProps {
  content: string;
  children: ReactNode;
  className?: string;
}

export function Tooltip({ content, children, className }: TooltipProps) {
  const [visible, setVisible] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const show = () => {
    timerRef.current = setTimeout(() => setVisible(true), 400);
  };
  const hide = () => {
    if (timerRef.current) clearTimeout(timerRef.current);
    setVisible(false);
  };

  return (
    <span className={`${styles.trigger} ${className ?? ""}`} onMouseEnter={show} onMouseLeave={hide}>
      {children}
      {visible && (
        <span className={styles.tip} role="tooltip">
          {content}
        </span>
      )}
    </span>
  );
}
