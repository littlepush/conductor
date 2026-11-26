import { Icon } from "../../components/icons";
import { formatRelativeDay, workdirName } from "../../lib/format";
import type { SessionDot } from "./sessionStatus";
import styles from "./SessionItem.module.css";






interface SessionItemProps {

  dot: SessionDot;
  title: string;

  provider: string;
  workdir: string;

  updatedAt: string;
  selected?: boolean;

  draft?: boolean;

  offline?: boolean;

  autoFocus?: boolean;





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
        {
}
        <span className={styles.workdir} title={workdir}>
          {workdirName(workdir)}
        </span>
        <span className={styles.time}>{formatRelativeDay(updatedAt)}</span>
      </div>
    </div>
  );
}
