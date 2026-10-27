import type { ButtonHTMLAttributes } from "react";

import { Icon, type IconName } from "./icons";
import styles from "./IconButton.module.css";

// 图标按钮（S0.3 四态）。danger 用于危险操作（配合 InlineConfirm 做二次确认）。

interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  icon: IconName;
  danger?: boolean;
  size?: number;
  label: string;
}

export function IconButton({ icon, danger = false, size = 16, label, className, ...rest }: IconButtonProps) {
  const classes = [styles.iconButton, danger ? styles.danger : "", className ?? ""].filter(Boolean).join(" ");
  return (
    <button type="button" className={classes} aria-label={label} title={label} {...rest}>
      <Icon name={icon} size={size} />
    </button>
  );
}
