import type { ReactNode } from "react";

import styles from "./Field.module.css";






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
