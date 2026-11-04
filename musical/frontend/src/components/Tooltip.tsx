import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import styles from "./Tooltip.module.css";

// 提示：包住任意触发元素，悬停约 400ms（可用 delayMs 调）后在上方显示提示内容。
// - block：触发器按块级渲染——包住整行这类块级内容时不改变原有布局
//   （缺省 inline-flex，适合包按钮 / 文字片段）；
// - placement：浮层出现位置，上（缺省）或下（行级提示往下弹，避开滚动容器上缘）；
// - multiline：浮层允许多行（label + value 结构的长内容），缺省单行 nowrap。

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
