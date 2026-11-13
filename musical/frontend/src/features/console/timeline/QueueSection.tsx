// QueueSection（QUEUED 区 + C-Queue_Row 700×28）：
// - 区头 "QUEUED n" + 右侧 dim 说明 "run sequentially after current turn"（可折叠）；
// - 排队行（bg-elevated）：抓手 + 序号 + 文本 + 附件数 + 三动作——
//   ▶ 立即执行（POST …/queue/{id}/run，§4.2h 三种 202 形态）/
//   ✎ 编辑（撤销 → 回填输入区草稿，api.md §4.2h 约定模式）/ ✕ 撤销（DELETE）。
// 队列数据 = 时间线 store 的队列快照（WS 帧 + 重连快照重建；轮询通道同构）。

import { memo, useState } from "react";

import { Icon } from "../../../components/icons";
import { runQueueItem, withdrawQueueItem } from "../../../lib/api/sessions";
import type { QueueItem, ServerEntry } from "../../../lib/api/types";
import { EMPTY_DRAFT, useDraftStore } from "../../../stores/draft";
import styles from "./QueueSection.module.css";

interface QueueSectionProps {
  server: ServerEntry;
  sessionId: string;
  queue: QueueItem[];
  draftKey: string;
  onChanged: () => void;
  onError: (message: string) => void;
}

/** 排队项的展示文本（第一个 text 块）与附件数（resource_link 块数）。 */
export function queueItemText(item: QueueItem): string {
  const block = item.prompt.find((entry) => entry.type === "text");
  return block && block.type === "text" ? block.text : "(attachment only)";
}

export function queueItemAttachmentCount(item: QueueItem): number {
  return item.prompt.filter((entry) => entry.type === "resource_link").length;
}

function QueueRowInner({
  item,
  index,
  busy,
  onRun,
  onEdit,
  onWithdraw,
}: {
  server: ServerEntry;
  sessionId: string;
  item: QueueItem;
  index: number;
  busy: boolean;
  onRun: () => void;
  onEdit: () => void;
  onWithdraw: () => void;
}) {
  const attachments = queueItemAttachmentCount(item);
  return (
    <div className={styles.queueRow}>
      <span className={styles.grip}>
        <Icon name="grip-vertical" size={11} />
      </span>
      <span className={styles.queueId}>q{index + 1}</span>
      <span className={styles.queueText}>{queueItemText(item)}</span>
      {attachments > 0 && (
        <span className={styles.queueAttach}>
          <Icon name="paperclip" size={11} />
          {attachments}
        </span>
      )}
      <span className={styles.queueActions}>
        <button
          type="button"
          className={`${styles.queueAction} ${styles.queueRun}`}
          aria-label="Run now"
          disabled={busy}
          onClick={onRun}
        >
          <Icon name="play" size={12} />
        </button>
        <button
          type="button"
          className={styles.queueAction}
          aria-label="Edit and refill composer"
          disabled={busy}
          onClick={onEdit}
        >
          <Icon name="pencil" size={12} />
        </button>
        <button
          type="button"
          className={`${styles.queueAction} ${styles.queueWithdraw}`}
          aria-label="Withdraw from queue"
          disabled={busy}
          onClick={onWithdraw}
        >
          <Icon name="x" size={12} />
        </button>
      </span>
    </div>
  );
}

function QueueSectionInner({ server, sessionId, queue, draftKey, onChanged, onError }: QueueSectionProps) {
  const [open, setOpen] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const updateDraft = useDraftStore((s) => s.updateDraft);
  const draft = useDraftStore((s) => s.drafts[draftKey]) ?? EMPTY_DRAFT;

  const fail = (error: unknown) => {
    onError(error instanceof Error ? error.message : String(error));
  };

  const run = (item: QueueItem) => {
    setBusyId(item.queue_id);
    runQueueItem(server, sessionId, item.queue_id)
      .then(() => {
        onChanged();
      })
      .catch(fail)
      .finally(() => {
        setBusyId(null);
      });
  };

  const withdraw = (item: QueueItem): Promise<void> =>
    withdrawQueueItem(server, sessionId, item.queue_id)
      .then(() => undefined)
      .catch((error: unknown) => {
        fail(error);
        throw error;
      });

  /** 编辑回填：撤销排队项 → prompt 块写回输入区草稿（api.md §4.2h 约定模式）。 */
  const edit = (item: QueueItem) => {
    setBusyId(item.queue_id);
    withdraw(item)
      .then(() => {
        const text = item.prompt
          .filter((block): block is { type: "text"; text: string } => block.type === "text")
          .map((block) => block.text)
          .join("\n");
        const attachments = item.prompt
          .filter((block) => block.type === "resource_link")
          .map((block) => ({ name: block.uri.split("/").filter(Boolean).pop() ?? block.uri, uri: block.uri, size: 0 }));
        updateDraft(draftKey, {
          text: draft.text ? `${draft.text}\n${text}` : text,
          attachments: [...draft.attachments, ...attachments],
          provider: item.provider ?? draft.provider,
          agent: item.agent ?? draft.agent,
          thoughtLevel: item.thought_level ?? draft.thoughtLevel,
          template: item.conductor_template?.name ?? draft.template,
          autoChooseEnabled: Boolean(item.auto_choose_enabled),
          workdir: item.workdir || draft.workdir,
        });
        onChanged();
      })
      .catch(() => undefined)
      .finally(() => {
        setBusyId(null);
      });
  };

  return (
    <div className={styles.section}>
      <button type="button" className={styles.sectionHead} onClick={() => setOpen((v) => !v)}>
        <span className={styles.sectionTitle}>
          QUEUED <span className={styles.sectionCount}>{queue.length}</span>
        </span>
        <span className={styles.sectionHint}>
          run sequentially after current turn
          <span className={styles.sectionChevron}>
            <Icon name={open ? "chevron-up" : "chevron-down"} size={11} />
          </span>
        </span>
      </button>
      {open && (
        <div className={styles.queueList}>
          {queue.map((item, index) => (
            <QueueRowInner
              key={item.queue_id}
              server={server}
              sessionId={sessionId}
              item={item}
              index={index}
              busy={busyId !== null}
              onRun={() => run(item)}
              onEdit={() => edit(item)}
              onWithdraw={() => {
                setBusyId(item.queue_id);
                withdraw(item)
                  .then(onChanged)
                  .catch(() => undefined)
                  .finally(() => setBusyId(null));
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}

export const QueueSection = memo(QueueSectionInner);

/** 单个排队行（C-Queue_Row 700×28；组件预览路由用）。 */
export const QueueRow = memo(QueueRowInner);
