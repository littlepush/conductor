import type { ReactNode } from "react";

import styles from "./Field.module.css";

// 堆叠字段行（Issue #122 收敛为唯一实现）：标签在上、通栏控件在下。
// 原先 StepInspector / TemplateSettingsDrawer / RuleEditor 各复制一份，
// 现统一从本模块导入。标签走 body 字体（Issue #83：叙述文字用 body，
// mono 只留给代码与数据值）。

export interface FieldProps {
  label: string;
  section?: string;
  children: ReactNode;
}

export function Field({ label, section, children }: FieldProps) {
  return (
    <div className={styles.field} data-section={section}>
      <span className={styles.label}>{label}</span>
      {children}
    </div>
  );
}
