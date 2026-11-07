import { Icon } from "../../components/icons";
import { formatRelativeDay, workdirName } from "../../lib/format";
import type { SessionDot } from "./sessionStatus";
import styles from "./SessionItem.module.css";

// C-Session_Item（components.md 定稿 236 × 54；定稿图 C-Session_Item.png 474×110 @2x）：
// 侧栏里的一个会话条目。构成与状态见 sessionStatus.ts（圆点六种形态：五色素点 +
// wait 橙环呼吸 = 等待人工）与 SessionItem.module.css。空白草稿条目是 SessionItem
// 的一个用法（isDraft），标题斜体、元信息行首段为 "draft"。

interface SessionItemProps {
  /** 圆点状态（ok / warn / err / dim / info / wait，见 sessionStatus.ts） */
  dot: SessionDot;
  title: string;
  /** 元信息行首段：服务商名；草稿传 "draft" */
  provider: string;
  workdir: string;
  /** 条目时间（ISO 字符串 → formatRelativeDay） */
  updatedAt: string;
  selected?: boolean;
  /** 空白草稿条目（标题斜体） */
  draft?: boolean;
  /** 所在分组离线（缓存条目整体置灰展示） */
  offline?: boolean;
  /** 自动聚焦（组件预览页呈现焦点描边态用） */
  autoFocus?: boolean;
  /**
   * 描边呈现（accent 边框、无填充）：C-Session_Item 组件定稿图的形态。
   * S2.4 页面定稿的选中态是填充（selected），两张定稿图并存，
   * 组件两种呈现都实现，页面用 selected、组件预览用 framed。
   */
  framed?: boolean;
  onClick?: () => void;
  onClose?: () => void;
}

export function SessionItem({
  dot,
  title,
  provider,
  workdir,
  updatedAt,
  selected = false,
  draft = false,
  offline = false,
  autoFocus = false,
  framed = false,
  onClick,
  onClose,
}: SessionItemProps) {
  return (
    <div
      role="button"
      tabIndex={0}
      autoFocus={autoFocus}
      className={[
        styles.item,
        selected ? styles.selected : "",
        framed ? styles.framed : "",
        offline ? styles.offline : "",
      ]
        .filter(Boolean)
        .join(" ")}
      onClick={onClick}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onClick?.();
        }
      }}
    >
      <div className={styles.titleRow}>
        <span className={`${styles.dot} ${styles[`dot-${dot}`]}`} />
        <span className={`${styles.title} ${draft ? styles.draftTitle : ""}`}>{title}</span>
        <button
          type="button"
          className={styles.close}
          aria-label={`Close ${title}`}
          title="Close tab"
          onClick={(event) => {
            // 关闭页签是纯浏览器侧动作，不冒泡成「打开会话」
            event.stopPropagation();
            onClose?.();
          }}
        >
          <Icon name="x" size={12} />
        </button>
      </div>
      <div className={styles.metaRow}>
        <span className={styles.provider}>{provider}</span>
        <span className={styles.sep}>·</span>
        {/* 只显示最后一段目录名（全路径太长，2026-11-05 用户反馈）；全路径在
            title 悬停提示里保留 */}
        <span className={styles.workdir} title={workdir}>
          {workdirName(workdir)}
        </span>
        <span className={styles.time}>{formatRelativeDay(updatedAt)}</span>
      </div>
    </div>
  );
}
