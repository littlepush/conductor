// Msg User（C-Msg_User 760×49）：用户消息行——正文散文不套卡（design-spec §一.3），
// 附件 resource_link 块渲染为 chip。组件图复刻：文本行 + 📎 file.txt chip。

import { memo } from "react";

import { Markdown } from "../../../components/Markdown";
import { Icon } from "../../../components/icons";
import type { MessageItem } from "../../../lib/api/types";
import styles from "./MsgUser.module.css";

/** 从 file:// uri 取附件展示名（最后一段路径）。 */
export function attachmentName(uri: string): string {
  const clean = uri.replace(/[?#].*$/, "");
  const segment = clean.split("/").filter(Boolean).pop();
  return segment ?? uri;
}

interface MsgUserProps {
  message: MessageItem;
}

function MsgUserInner({ message }: MsgUserProps) {
  const blocks = Array.isArray(message.content) ? message.content : [];
  const attachments = blocks
    .map((block) => {
      if (block && typeof block === "object" && (block as { type?: string }).type === "resource_link") {
        return ((block as { uri?: string }).uri as string) ?? null;
      }
      return null;
    })
    .filter((uri): uri is string => typeof uri === "string" && uri.length > 0);

  return (
    <div className={styles.msgUser}>
      <span className={styles.prompt}>❯</span>
      {message.text && (
        <div className={styles.text}>
          {/* markdown 渲染（2026-11-03 用户反馈）：用户可能粘贴代码 / 表格 */}
          <Markdown text={message.text} />
        </div>
      )}
      {attachments.length > 0 && (
        <div className={styles.attachRow}>
          {attachments.map((uri) => (
            <span key={uri} className={styles.attachChip}>
              <Icon name="paperclip" size={11} />
              {attachmentName(uri)}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export const MsgUser = memo(MsgUserInner);
