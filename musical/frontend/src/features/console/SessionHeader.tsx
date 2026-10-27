import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { IconButton } from "../../components/IconButton";
import { Icon } from "../../components/icons";
import { useServersHealth } from "../settings/hooks";
import type { ServerEntry, SessionDetail } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import type { ConsoleFixture } from "./consoleFixture";
import styles from "./SessionHeader.module.css";

// S2 会话头（navigation.md「S2 会话头」）：
// - workdir chip：点击复制路径到剪贴板（短暂勾反馈）；
// - server tag：会话归属服务器的只读标识；
// - template chip：点击进 S3.3 载入该模板（#/settings/templates/:name?server=，携带归属服务器）；
// - 右侧：空白草稿显示 "draft · not created"；会话显示在途 turn 摘要（时间线本体 U6）；
// - ⋯ 菜单壳：Rename / Copy session_id / Export Transcript / Delete 是 U6 内容，
//   本期按禁用态呈现（设计稿 S2.4 只有关闭的 ⋯ 按钮，无展开形态）。

interface SessionHeaderProps {
  server: ServerEntry;
  /** null = 空白草稿页 */
  session: SessionDetail | null;
  draftTemplate: string | null;
  /** 草稿态 workdir（会话页用会话缺省值，草稿页用草稿/S1 所选） */
  draftWorkdir?: string;
  /** 草稿态标题（设计稿："blank session · draft"） */
  draftTitle?: string;
}

export function SessionHeader({ server, session, draftTemplate, draftWorkdir = "", draftTitle }: SessionHeaderProps) {
  const navigate = useNavigate();
  const [menuOpen, setMenuOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);

  const fx = useFixture<ConsoleFixture>();
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;
  const health = useServersHealth([server], fixtureHealth);
  const online = health[0]?.kind === "ok";

  useEffect(() => {
    if (!menuOpen) {
      return;
    }
    const onPointerDown = (event: PointerEvent) => {
      if (menuRef.current && !menuRef.current.contains(event.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [menuOpen]);

  const workdir = session?.default_workdir ?? draftWorkdir;
  const title = session ? session.title || "(untitled)" : (draftTitle ?? "blank session · draft");
  const templateName = session?.active_turn?.template_name ?? draftTemplate;
  const templateLabel = templateName
    ? session?.active_turn?.template_name
      ? `${templateName} v${session.active_turn.template_version ?? "?"}`
      : templateName
    : null;

  const activeTurn = session?.active_turn ?? null;
  const running = activeTurn !== null;

  const copyWorkdir = () => {
    if (!workdir) {
      return;
    }
    void navigator.clipboard?.writeText(workdir).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1200);
    });
  };

  return (
    <div className={styles.header}>
      <span className={`${styles.title} ${session ? "" : styles.titleDraft}`}>{title}</span>

      <span className={styles.serverTag}>
        <Icon name="server" size={12} />
        {server.name.toLowerCase()}
      </span>

      <button
        type="button"
        className={styles.workdirChip}
        title={workdir ? `Copy ${workdir}` : "no workdir"}
        disabled={!workdir}
        onClick={copyWorkdir}
      >
        <Icon name="folder" size={12} />
        <span className={styles.workdirPath}>{workdir || "–"}</span>
        {copied ? <Icon name="check" size={11} /> : <Icon name="copy" size={11} />}
      </button>

      {templateLabel && (
        <button
          type="button"
          className={`${styles.templateChip} ${!session ? styles.templateChipActive : ""}`}
          title={`Open template ${templateName}`}
          onClick={() =>
            navigate(`/settings/templates/${encodeURIComponent(templateName as string)}?server=${server.id}`)
          }
        >
          <Icon name="workflow" size={12} />
          {templateLabel}
        </button>
      )}

      <div className={styles.right}>
        {!session ? (
          <span className={styles.statusText}>draft · not created</span>
        ) : (
          <span className={`${styles.statusText} ${running ? styles.statusTextRunning : ""}`}>
            {activeTurn
              ? `${activeTurn.turn_id} · ${activeTurn.status.toUpperCase()}`
              : "idle"}
            {!online ? " · server offline" : ""}
          </span>
        )}
        <div className={styles.menuTrigger} ref={menuRef}>
          <IconButton
            icon="ellipsis"
            size={15}
            label="Session menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
          />
          {menuOpen && (
            <div className={styles.menu}>
              <div className={`${styles.menuHint} text-note`}>session actions</div>
              <button type="button" className={styles.menuItem} disabled>
                <Icon name="pencil" size={12} />
                Rename
              </button>
              <button type="button" className={styles.menuItem} disabled>
                <Icon name="copy" size={12} />
                Copy session_id
              </button>
              <button type="button" className={styles.menuItem} disabled>
                <Icon name="download" size={12} />
                Export Transcript
              </button>
              <button type="button" className={styles.menuItem} disabled>
                <Icon name="trash-2" size={12} />
                Delete
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
