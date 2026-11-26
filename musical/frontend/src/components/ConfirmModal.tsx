import type { ReactNode } from "react";

import { Button } from "./Button";
import { Modal } from "./Modal";







interface ConfirmModalProps {
  open: boolean;
  onClose: () => void;
  title: string;

  children: ReactNode;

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
