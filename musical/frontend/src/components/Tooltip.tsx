import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import styles from "./Tooltip.module.css";







interface TooltipProps {
  content: ReactNode;
  children: ReactNode;
  className?: string;
  delayMs?: number;
  block?: boolean;
  placement?: "top" | "bottom";
  multiline?: boolean;
}

export function Tooltip({
  content,
  children,
  className,
  delayMs = 400,
  block = false,
  placement = "top",
  multiline = false,
}: TooltipProps) {
  const [visible, setVisible] = useState(false);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const show = () => {
    timerRef.current = setTimeout(() => setVisible(true), delayMs);
  };
  const hide = () => {
    if (timerRef.current) clearTimeout(timerRef.current);
    setVisible(false);
  };

  return (
    <span
      className={`${styles.trigger} ${block ? styles.triggerBlock : ""} ${className ?? ""}`}
      onMouseEnter={show}
      onMouseLeave={hide}
    >
      {children}
      {visible && (
        <span
          className={`${styles.tip} ${placement === "bottom" ? styles.tipBottom : ""} ${multiline ? styles.tipMultiline : ""}`}
          role="tooltip"
        >
          {content}
        </span>
      )}
    </span>
  );
}
