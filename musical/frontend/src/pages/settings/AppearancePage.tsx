import { Icon } from "../../components/icons";
import { Segmented } from "../../components/Segmented";
import { SkinPreview } from "../../components/SkinPreview";
import { useFixture } from "../../lib/fixture";
import { SKINS, useUiStore, type Density, type Skin } from "../../stores/ui";
import styles from "./AppearancePage.module.css";

// S3 设置 - 外观（designs/web/screens/S3-设置中心.png）：
// 皮肤卡 ×3（terminal / phantom / paper，实时预览各自配色）+ CUSTOM 禁用虚线卡
// （键位 conductor.skin.custom 已预留，本期只渲染不写入，design-spec §四）+
// 密度切换（standard / compact）。皮肤与密度都是纯前端设置（stores/ui.ts），
// 切换即时生效、存 localStorage、刷新保持。
// 走查批 G12：密度从页面级页签改为分段选择器（取值控件，不是两个子页面）。

// 密度分段：设计稿顺序是 COMPACT 在前、STANDARD 在后
const DENSITY_ITEMS = [
  { key: "compact", label: "COMPACT" },
  { key: "standard", label: "STANDARD" },
];

export function AppearancePage() {
  const skin = useUiStore((s) => s.skin);
  const density = useUiStore((s) => s.density);
  const setSkin = useUiStore((s) => s.setSkin);
  const setDensity = useUiStore((s) => s.setDensity);

  // fixture 态：密度切到 COMPACT（复刻设计稿示例状态；皮肤跟随当前值，self 回归时随皮肤走）
  const fx = useFixture("appearance");

  return (
    <div className={styles.page}>
      <div className={styles.title}>APPEARANCE</div>
      <div className={styles.subtitle}>Skin applies instantly and is remembered · sets the default for new windows</div>

      <div className={styles.cards} role="radiogroup" aria-label="Skin">
        {SKINS.map((item) => (
          <SkinCard key={item} skin={item} selected={item === skin} onSelect={() => setSkin(item)} />
        ))}
        <div className={styles.customCard} role="radio" aria-checked={false} aria-disabled="true" tabIndex={-1}>
          <Icon name="plus" size={18} className={styles.customIcon} />
          <span className={styles.customName}>CUSTOM</span>
          <span className={styles.customNote}>P2 · planned</span>
        </div>
      </div>

      <div className={styles.densityLabel}>DENSITY</div>
      <Segmented
        items={DENSITY_ITEMS}
        active={fx.kind === "on" ? "compact" : density}
        onChange={(key) => setDensity(key as Density)}
        className={styles.densityTabs}
        ariaLabel="Density"
      />
    </div>
  );
}

function SkinCard({ skin, selected, onSelect }: { skin: Skin; selected: boolean; onSelect: () => void }) {
  return (
    <div
      className={`${styles.card} ${selected ? styles.selected : ""}`}
      role="radio"
      aria-checked={selected}
      tabIndex={0}
      onClick={onSelect}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onSelect();
        }
      }}
    >
      <SkinPreview skin={skin} className={styles.previewInCard} />
      <div className={styles.cardFooter}>
        <span className={styles.radio} />
        <span className={styles.cardName}>{skin[0].toUpperCase() + skin.slice(1)}</span>
        {skin === "terminal" && (
          <span className={styles.defaultBadge}>
            <Icon name="check" size={9} />
            DEFAULT
          </span>
        )}
      </div>
    </div>
  );
}
