// 技能候选弹层（设计方案《Musical 输入框斜杠选择 skill》§4.6）：
// 空输入框键入 / 触发，由 Composer 持有开关状态并拦截键盘。本组件只负责
// 展示与点选：绝对定位在输入盒上方（drop-up，不挤压布局），最多 10 行
// 条目超出滚动（MENU_PANEL_MAX_HEIGHT），组头 + 候选行（图标 / 名称 /
// 来源 / 描述）+ 底部注记行，几何与形态对标 S1.2 workdir 补全浮层。
// 键盘导航（↑↓ / Enter / Tab / Esc / 空格）在 Composer 的 onKeyDown 里
// 处理，高亮项经 activeIndex（过滤后扁平序）传入。

import { Icon } from "../../components/icons";
import { MENU_PANEL_MAX_HEIGHT } from "../../components/menuPanel";
import type { SkillMenuGroup, SkillMenuItem } from "./skillToken";
import styles from "./promptInput.module.css";

interface SkillMenuProps {
  /** 过滤后的分组（顺序 = 候选扁平序，activeIndex 按同一顺序计） */
  groups: SkillMenuGroup[];
  /** 键盘高亮项的扁平下标 */
  activeIndex: number;
  /** 候选总数（分组内条目之和，空态与 aria 判定用） */
  total: number;
  /** 底部注记行文案 */
  note: string;
  /** 空态文案：无技能数据 vs 过滤无匹配 */
  emptyMessage: string;
  onPick: (item: SkillMenuItem) => void;
}

export function SkillMenu({ groups, activeIndex, total, note, emptyMessage, onPick }: SkillMenuProps) {
  // 组内条目的扁平下标起点（渲染顺序 = 分组顺序 = 过滤数组顺序）
  let offset = 0;
  const groupsWithOffset = groups.map((group) => {
    const start = offset;
    offset += group.items.length;
    return { ...group, start };
  });
  return (
    <div className={styles.skillMenu} role="listbox" aria-label="Skills">
      <div
        className={`${styles.skillMenuScroll} overlay-scroll`}
        style={{ maxHeight: MENU_PANEL_MAX_HEIGHT }}
      >
        {total === 0 ? (
          <div className={styles.skillMenuEmpty}>{emptyMessage}</div>
        ) : (
          groupsWithOffset.map((group) => (
            <div key={group.head}>
              <div className={`${styles.skillMenuHead} text-field-label`}>{group.head}</div>
              {group.items.map((item, index) => {
                const flat = group.start + index;
                return (
                  <button
                    key={`${item.provider}:${item.id}`}
                    type="button"
                    role="option"
                    aria-selected={flat === activeIndex}
                    id={`skill-option-${flat}`}
                    className={`${styles.skillMenuRow} ${flat === activeIndex ? styles.skillMenuRowActive : ""}`}
                    // 弹层抢焦点会让 textarea blur、打断输入；压住默认行为，
                    // 焦点留在输入框（外点关闭监听也依赖 composerRef 内点击不 blur）
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => onPick(item)}
                  >
                    <Icon name="sparkles" size={13} className={styles.skillMenuIcon} />
                    <span className={styles.skillMenuName}>{item.name}</span>
                    <span className={styles.skillMenuTag}>{item.source}</span>
                    <span className={styles.skillMenuDesc}>{item.description}</span>
                  </button>
                );
              })}
            </div>
          ))
        )}
      </div>
      <div className={styles.skillMenuNote}>{note}</div>
    </div>
  );
}
