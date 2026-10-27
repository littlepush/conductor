import type { ReactNode } from "react";

import styles from "./Link.module.css";

// 链接（S0.3 两态：default accent / hover 下划线）。
// 传 href 时是 <a>，传 onClick 时是按钮形态（界面内导航用）。

interface LinkProps {
  children: ReactNode;
  href?: string;
  onClick?: () => void;
  className?: string;
}

export function Link({ children, href, onClick, className }: LinkProps) {
  const cls = `${styles.link} ${className ?? ""}`;
  if (href) {
    return (
      <a className={cls} href={href}>
        {children}
      </a>
    );
  }
  return (
    <button type="button" className={cls} onClick={onClick}>
      {children}
    </button>
  );
}
