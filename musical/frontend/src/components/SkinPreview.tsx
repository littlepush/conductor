import styles from "./SkinPreview.module.css";

// C-Skin_Preview（components.md：200 × 132，皮肤缩略示意）。
// 调用处负责局部换肤：在组件外层套 className="skin-def" data-skin={skin}
// （tokens.css 的内置皮肤变量与运行时注入的自定义皮肤变量都对 .skin-def
// 生效），多卡同屏各显示各自皮肤。skin 传内置皮肤名或自定义皮肤 id
// （musical Issue #123）。水平方向左固定、右自适应：S3 页内实例比组件图宽，
// 设计稿两处实测同口径。

interface SkinPreviewProps {
  /** 内置皮肤名或自定义皮肤 id（api.md §4.8）。 */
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
