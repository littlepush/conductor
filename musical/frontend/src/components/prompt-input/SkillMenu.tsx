







import { Icon } from "../../components/icons";
import { MENU_PANEL_MAX_HEIGHT } from "../../components/menuPanel";
import type { SkillMenuGroup, SkillMenuItem } from "./skillToken";
import styles from "./promptInput.module.css";

interface SkillMenuProps {

  groups: SkillMenuGroup[];

  activeIndex: number;

  total: number;

  note: string;

  emptyMessage: string;
  onPick: (item: SkillMenuItem) => void;
}

export function SkillMenu({ groups, activeIndex, total, note, emptyMessage, onPick }: SkillMenuProps) {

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
