import { useEffect, useRef } from "react";

import { Icon } from "../../../components/icons";
import type { StepType } from "./model";
import styles from "./AddStepMenu.module.css";

// +ADD STEP 浮层（S3.3 定稿图 / navigation.md）：顶栏按钮下方弹出，只有两种节点。
// 点击选项把对应类型的新步骤落到画布（设计稿注记：dropped on canvas as step_N,
// rename later——占位名在 Inspector 的 NAME 里改）。

export interface AddStepMenuProps {
  open: boolean;
  onClose: () => void;
  onPick: (type: StepType) => void;
}

const OPTIONS: { type: StepType; icon: "bot" | "hand"; title: string; desc: string }[] = [
  { type: "agent", icon: "bot", title: "Agent Step", desc: "provider + agent · output contract / artifacts" },
  { type: "human", icon: "hand", title: "Human Step", desc: "human gate · marker contract only · no provider" },
];

export function AddStepMenu({ open, onClose, onPick }: AddStepMenuProps) {
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onClose();
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div ref={rootRef} className={styles.menu} role="menu" aria-label="add step">
      {OPTIONS.map((option) => (
        <button
          key={option.type}
          type="button"
          role="menuitem"
          className={styles.option}
          onClick={() => {
            onPick(option.type);
            onClose();
          }}
        >
          <span className={styles.optionIcon}>
            <Icon name={option.icon} size={14} />
          </span>
          <span className={styles.optionBody}>
            <span className={styles.optionTitle}>{option.title}</span>
            <span className={styles.optionDesc}>{option.desc}</span>
          </span>
        </button>
      ))}
      <div className={styles.note}>only two node types · dropped on canvas as step_N, rename later</div>
    </div>
  );
}
