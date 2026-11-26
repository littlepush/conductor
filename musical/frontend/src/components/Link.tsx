import type { ReactNode } from "react";

import styles from "./Link.module.css";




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
