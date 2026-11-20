import { useState } from "react";
import { useNavigate } from "react-router";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { showToast } from "../../components/toastStore";
import { buildTranscript } from "../../features/console/timeline/model";
import { deleteSession, renameSession } from "../../lib/api/sessions";
import { queryKeys } from "../../lib/query";
import type { ServerEntry, SessionDetail } from "../../lib/api/types";
import { useTimelineStore } from "../../features/console/timeline/store";

import styles from "./MobileConsolePage.module.css";

// ⋯ 会话菜单（mobile 方案 M3，定稿图 M2.13）：五项 =
// Rename（就地输入 → PATCH）/ Copy session_id / Copy workdir /
// Export Transcript（已加载消息本地生成 md 下载，无服务端接口）/
// Delete（行内二次确认 → DELETE → 回 HOME）。
// 动作与 web SessionHeader 菜单同一批 API 与口径。
export function SessionMenu({
  open,
  onClose,
  server,
  session,
  workdir,
}: {
  open: boolean;
  onClose: () => void;
  server: ServerEntry;
  session: SessionDetail | null;
  workdir: string;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [menuError, setMenuError] = useState<string | null>(null);

  const renameMutation = useMutation({
    mutationFn: (value: string) => renameSession(server, session?.session_id ?? "", value),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
      void queryClient.invalidateQueries({ queryKey: queryKeys.session(server.id, session?.session_id ?? "") });
      setRenaming(false);
      onClose();
    },
    onError: (error) => setMenuError(error instanceof Error ? error.message : String(error)),
  });

  const deleteMutation = useMutation({
    mutationFn: () => deleteSession(server, session?.session_id ?? ""),
    onSuccess: () => {
      // Explicit delete: the timeline cache is cleared with the session
      // (a normal switch away keeps it, Issue #277 item 5)
      const deletedId = session?.session_id;
      if (deletedId) {
        useTimelineStore.getState().resetSession(server.id, deletedId);
      }
      void queryClient.invalidateQueries({ queryKey: [server.id, "sessions"] });
      onClose();
      navigate("/m/home");
    },
    onError: (error) => setMenuError(error instanceof Error ? error.message : String(error)),
  });

  if (!open || !session) {
    return null;
  }

  const exportTranscript = () => {
    const timeline = useTimelineStore.getState().sessions[`${server.id}/${session.session_id}`];
    if (!timeline) {
      return;
    }
    const markdown = buildTranscript(session.title, timeline);
    const blob = new Blob([markdown], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${session.session_id}-transcript.md`;
    anchor.click();
    URL.revokeObjectURL(url);
    onClose();
  };

  const copy = (text: string) => {
    void navigator.clipboard?.writeText(text).then(() => showToast("copied"));
    onClose();
  };

  return (
    <div className={styles.drawerScrim} onClick={onClose}>
      <div className={styles.menuSheet} onClick={(event) => event.stopPropagation()}>
        {renaming ? (
          <div className={styles.menuRenameRow}>
            <input
              className={styles.menuRenameInput}
              value={renameValue}
              onChange={(event) => setRenameValue(event.target.value)}
              placeholder={session.title}
              autoFocus
              spellCheck={false}
            />
            <button
              type="button"
              className={styles.menuRenameSave}
              onClick={() => renameMutation.mutate(renameValue.trim() || session.title)}
            >
              SAVE
            </button>
          </div>
        ) : (
          <>
            <MenuRow icon="✎" label="Rename session" onClick={() => { setRenameValue(session.title); setRenaming(true); }} />
            <MenuRow icon="⧉" label="Copy session_id" onClick={() => copy(session.session_id)} />
            <MenuRow icon="⧉" label="Copy workdir" onClick={() => copy(workdir)} />
            <MenuRow icon="⤓" label="Export Transcript" onClick={exportTranscript} />
            <MenuRow
              icon="🗑"
              label="Delete"
              danger
              onClick={() => {
                if (confirmingDelete) {
                  deleteMutation.mutate();
                } else {
                  setConfirmingDelete(true);
                }
              }}
            />
            {confirmingDelete ? (
              <div className={styles.menuDeleteConfirm}>
                delete → tap again to confirm
                <button type="button" className={styles.menuDeleteNo} onClick={() => setConfirmingDelete(false)}>
                  cancel
                </button>
              </div>
            ) : null}
            <div className={styles.menuNote}>The .md transcript is built locally from loaded messages · no server endpoint involved</div>
            {menuError ? <div className={styles.menuError}>✕ {menuError}</div> : null}
          </>
        )}
      </div>
    </div>
  );
}

function MenuRow({
  icon,
  label,
  onClick,
  danger,
}: {
  icon: string;
  label: string;
  onClick: () => void;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      className={`${styles.menuRow} ${danger ? styles.menuRowDanger : ""}`}
      onClick={onClick}
    >
      <span className={styles.menuRowIcon}>{icon}</span>
      {label}
    </button>
  );
}
