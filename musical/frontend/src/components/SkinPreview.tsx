import styles from "./SkinPreview.module.css";








interface SkinPreviewProps {

  skin: string;
  className?: string;
}

export function SkinPreview({ skin, className }: SkinPreviewProps) {
  return (
    <div
      className={[styles.preview, "skin-def", className ?? ""].filter(Boolean).join(" ")}
      data-skin={skin}
      role="img"
      aria-label={`${skin} skin preview`}
    >
      <span className={styles.topDot} />
      <span className={styles.topLine} />
      <span className={styles.sideLine1} />
      <span className={styles.sideLine2} />
      <span className={styles.sideLine3} />
      <div className={styles.chatArea}>
        <span className={styles.chatBar} />
        <span className={styles.chatBarBright} />
        <div className={styles.chatCard}>
          <span className={styles.chatLine1} />
          <span className={styles.chatLine2} />
        </div>
        <div className={styles.inputBox}>
          <span className={styles.inputLine} />
          <span className={styles.inputDot} />
        </div>
      </div>
    </div>
  );
}
