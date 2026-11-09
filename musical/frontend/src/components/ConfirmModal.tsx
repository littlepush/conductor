import type { ReactNode } from "react";

import { Button } from "./Button";
import { Modal } from "./Modal";

// 危险操作确认弹窗（2026-11-09 用户反馈 Issue #87：行内小确认条字号小、
// 可点击区域弱、与页面其他控件不协调，危险确认统一改走 Modal 弹窗）。
// 结构 = 标题 + 一句后果说明 + 底部右对齐「Cancel + 危险按钮」；
// Esc 与点遮罩 = 取消（Modal 已处理）；确认按钮不抢焦点，
// 避免误按 Enter 直接执行删除。

interface ConfirmModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  /** 正文：一句话说明操作后果。 */
  children: ReactNode;
  /** 确认按钮文字（默认 Delete）；取消固定为 Cancel。 */
  confirmLabel?: string;
  onConfirm: () => void;
}

export function ConfirmModal({ open, onClose, title, children, confirmLabel = "Delete", onConfirm }: ConfirmModalProps) {
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={title}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="danger"
            onClick={() => {
              onConfirm();
              onClose();
            }}
          >
            {confirmLabel}
          </Button>
        </>
      }
    >
      <span className="text-body">{children}</span>
    </Modal>
  );
}
