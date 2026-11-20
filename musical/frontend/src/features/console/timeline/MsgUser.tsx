// Msg User（C-Msg_User 760×49）：用户消息行——正文散文不套卡（design-spec §一.3），
// 附件 resource_link 块：图片渲染为可点击缩略图（点开文件查看抽屉预览，
// 2026-11-04 用户反馈），其余附件渲染为 chip。组件图复刻：文本行 + 📎 file.txt chip。

import { memo, useEffect, useMemo } from "react";
import { useQuery } from "@tanstack/react-query";

import { Markdown } from "../../../components/Markdown";
import { Icon } from "../../../components/icons";
import { getAttachmentBlob } from "../../../lib/api/uploads";
import type { MessageItem } from "../../../lib/api/types";
import { useFileViewerStore } from "../../../stores/fileViewer";
import { useServersStore } from "../../../stores/servers";
import styles from "./MsgUser.module.css";

/** 从 file:// uri 取附件展示名（最后一段路径；发布改写后即服务端附件名）。 */
export function attachmentName(uri: string): string {
  const clean = uri.replace(/[?#].*$/, "");
  const segment = clean.split("/").filter(Boolean).pop();
  return segment ?? uri;
}

const IMAGE_EXTENSIONS = ["png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "avif"];

/** 附件是否按图片渲染（扩展名口径，大小写不敏感）。 */
export function isImageAttachment(uri: string): boolean {
  const name = attachmentName(uri);
  const extension = name.split(".").pop()?.toLowerCase() ?? "";
  return IMAGE_EXTENSIONS.includes(extension);
}

interface MsgUserProps {
  message: MessageItem;
  /** 附件缩略图 / 抽屉预览的取数字段（ attachments 端点按会话归属） */
  serverId: string;
  sessionId: string;
}

/** 图片附件缩略图：字节走 attachments 端点（blob objectURL），点击开抽屉预览。 */
function ImageAttachment({ serverId, sessionId, name }: { serverId: string; sessionId: string; name: string }) {
  const server = useServersStore((s) => s.servers.find((item) => item.id === serverId) ?? null);
  const openFile = useFileViewerStore((s) => s.open);
  const query = useQuery({
    queryKey: ["attachment", serverId, sessionId, name],
    enabled: server !== null,
    retry: false,
    queryFn: () => getAttachmentBlob(server as NonNullable<typeof server>, sessionId, name),
  });
  // blob → objectURL 用 useMemo 派生（react-hooks/set-state-in-effect 禁止在
  // effect 里同步 setState）；回收在卸载 / 换数据的 effect 清理里做
  const url = useMemo(() => (query.data ? URL.createObjectURL(query.data) : null), [query.data]);
  useEffect(() => {
    return () => {
      if (url) {
        URL.revokeObjectURL(url);
      }
    };
  }, [url]);

  return (
    <button
      type="button"
      className={styles.imageThumb}
      title={`${name} · click to preview`}
      disabled={!url}
      onClick={() =>
        url &&
        openFile({
          kind: "attachment",
          serverId,
          sessionId,
          name,
        })
      }
    >
      {url ? (
        <img className={styles.imageThumbImg} src={url} alt={name} />
      ) : (
        <span className={styles.imageThumbPending}>
          <Icon name="paperclip" size={11} />
          {query.isError ? "unavailable" : "loading…"}
        </span>
      )}
    </button>
  );
}

function MsgUserInner({ message, serverId, sessionId }: MsgUserProps) {
  const blocks = Array.isArray(message.content) ? message.content : [];
  const attachments = blocks
    .map((block) => {
      if (block && typeof block === "object" && (block as { type?: string }).type === "resource_link") {
        const uri = (block as { uri?: string }).uri;
        return typeof uri === "string" && uri.length > 0 ? uri : null;
      }
      return null;
    })
    .filter((uri): uri is string => typeof uri === "string");
  const imageAttachments = attachments.filter(isImageAttachment);
  const fileAttachments = attachments.filter((uri) => !isImageAttachment(uri));

  return (
    <div className={styles.msgUser}>
      <span className={styles.prompt}>❯</span>
      {message.text && (
        <div className={styles.text}>
          {/* markdown 渲染（2026-11-03 用户反馈）：用户可能粘贴代码 / 表格 */}
          <Markdown text={message.text} />
        </div>
      )}
      {imageAttachments.length > 0 && (
        <div className={styles.imageRow}>
          {imageAttachments.map((uri) => (
            <ImageAttachment key={uri} serverId={serverId} sessionId={sessionId} name={attachmentName(uri)} />
          ))}
        </div>
      )}
      {fileAttachments.length > 0 && (
        <div className={styles.attachRow}>
          {fileAttachments.map((uri) => (
            <span key={uri} className={styles.attachChip}>
              <Icon name="paperclip" size={11} />
              {/* Long file names are cut off with an ellipsis (a 160-char
                  continuous file name once widened the scroll range by
                  796px, Issue #277 item 8); the full name stays available
                  via the hover title */}
              <span className={styles.attachChipName} title={attachmentName(uri)}>
                {attachmentName(uri)}
              </span>
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export const MsgUser = memo(MsgUserInner);
