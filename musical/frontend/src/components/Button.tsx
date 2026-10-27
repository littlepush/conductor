import type { ButtonHTMLAttributes, ReactNode } from "react";

import styles from "./Button.module.css";

// 按钮控件。variant 三种：primary（主操作）/ ghost（次要）/ danger（危险）。
// 状态样式（悬浮、按下、禁用）全部在 Button.module.css 里按 S0.3 规范实现，
// 调用方只关心 variant 与 disabled。

type Variant = "primary" | "ghost" | "danger";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  block?: boolean;
  children: ReactNode;
}

export function Button({ variant = "primary", block = false, className, children, ...rest }: ButtonProps) {
  const classes = [styles.button, styles[variant], block ? styles.block : "", className ?? ""]
    .filter(Boolean)
    .join(" ");
  return (
    <button type="button" className={classes} {...rest}>
      {children}
    </button>
  );
}
