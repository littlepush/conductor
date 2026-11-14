import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type ForwardedRef,
  type ReactNode,
} from "react";

import { ComposerInput, type ComposerInputHandle } from "./ComposerInput";
import { SkillMenu } from "./SkillMenu";
import {
  buildSkillItems,
  filterSkillItems,
  groupSkillItems,
  moveSkillActive,
  type SkillMenuItem,
} from "./skillToken";
import type { MetadataProviderEntry } from "../../lib/api/types";
import styles from "./promptInput.module.css";

// 共享 prompt 输入模块（Issue #122 WP4）：message 输入区与模板步骤 Instruction
// 共用同一实现——同一富文本载体（ComposerInput）、同一 "/" 技能候选弹层
// （SkillMenu + skillToken）、同一盒体样式与自动长高行为（决策 4/5/6：
// Instruction 本质与 message 输入框同款，都是 prompt 文本输入）。
//
// 本组件负责弹层生命周期（打开 / 过滤 / 键盘路由 / 外点关闭），调用方只提供
// 数据与少量钩子（另暴露 focus 命令转发——Issue #204：declared 等待接管
// 主输入区时，Composer 要把焦点送进编辑器）：
// - providers / activeProvider：技能候选与分组随 provider 收窄（调用方各自
//   的上下文——消息区是草稿选中的 provider，Instruction 是步骤的 provider）；
// - slashEnabled=false 关掉 "/" 触发（消息区编排模式不弹层）；
// - onPickFiles 不传则文件黏贴 / 拖放没有任何去处（Instruction 无附件能力）；
// - onEnter 不传则 Enter 保持编辑器默认换行（Instruction 的换行语义）；
//   传入时在弹层未打开的 Enter（无 ⇧、非输入法组合期）触发（消息区发送）。
// - actions：输入盒右下行动区插槽（消息区放 📎 / 🎤 / SEND 槽）。

export interface PromptInputProps {
  value: string;
  onChange: (text: string) => void;
  placeholder?: string;
  /** 无障碍名称（编辑器 aria-label），缺省 "Message"。 */
  ariaLabel?: string;
  /** metadata 全量 provider（成功 / 失败同构），技能候选的数据源。 */
  providers: MetadataProviderEntry[];
  /** 当前收窄候选与分组的 provider；未选时给全部 ok provider 的并集。 */
  activeProvider?: string | null;
  /** "/" 是否触发技能弹层，缺省 true（消息区编排模式传 false）。 */
  slashEnabled?: boolean;
  /** 技能选中后的附加动作（消息区联动设置 PROVIDER）。 */
  onSkillPicked?: (item: SkillMenuItem) => void;
  /** 粘贴 / 拖放文件回调；不传则文件被忽略（Instruction 无附件黏贴能力）。 */
  onPickFiles?: (files: File[]) => void;
  /** 弹层未打开时按 Enter（无 ⇧、非组合期）触发；不传保持默认换行。 */
  onEnter?: () => void;
  onFocus?: () => void;
  onBlur?: () => void;
  /** 输入盒右下行动区（消息区的附件 / 语音 / 发送槽）。 */
  actions?: ReactNode;
}

/** 命令式句柄：focus() 把焦点送进 contenteditable 编辑器（接管激活时用）。 */
export interface PromptInputHandle {
  focus(): void;
}

export const PromptInput = forwardRef<PromptInputHandle, PromptInputProps>(
  function PromptInput(
    {
      value,
      onChange,
      placeholder = "",
      ariaLabel,
      providers,
      activeProvider = null,
      slashEnabled = true,
      onSkillPicked,
      onPickFiles,
      onEnter,
      onFocus,
      onBlur,
      actions,
    }: PromptInputProps,
    ref: ForwardedRef<PromptInputHandle>,
  ) {
    const rootRef = useRef<HTMLDivElement>(null);
    const inputRef = useRef<ComposerInputHandle>(null);
    // focus 转发（Issue #204）：调用方经 ref 命令式送焦点，不感知内部结构
    useImperativeHandle(
      ref,
      () => ({
        focus: () => inputRef.current?.focus(),
      }),
      [],
    );
    const [menuOpen, setMenuOpen] = useState(false);
    const [active, setActive] = useState(0);
    // 当前分词的过滤词（"/" 之后的字符），由 ComposerInput 在输入 / 光标移动
    // 时上报（v2 弹层跟随光标所在分词，必须是显式状态）
    const [query, setQuery] = useState("");

    const skillItems = useMemo(
      () => buildSkillItems(providers, activeProvider),
      [providers, activeProvider],
    );
    const skillNames = useMemo(
      () => new Set(skillItems.map((item) => item.name)),
      [skillItems],
    );
    const filteredSkillItems = useMemo(
      () => filterSkillItems(skillItems, query),
      [skillItems, query],
    );
    const skillGroups = useMemo(
      () => groupSkillItems(filteredSkillItems, activeProvider),
      [filteredSkillItems, activeProvider],
    );

    // 过滤词变化（含弹层刚打开）时高亮回到第一项——「渲染期记录上一次的值并
    // 调整状态」模式（React 官方推荐写法，避免在 effect 里同步 setState）
    const [prevQuery, setPrevQuery] = useState(query);
    if (prevQuery !== query) {
      setPrevQuery(query);
      setActive(0);
    }

    const closeMenu = (clearTemp: boolean) => {
      setMenuOpen(false);
      // Esc = 放弃选择：只删光标所在的未确认 "/过滤词" 分词，其余文本保留
      // （v2 弹层跟随光标所在分词，不再整段清空——多分词场景下尤其必要）
      if (clearTemp) {
        inputRef.current?.deleteSlashToken();
      }
    };

    const pickSkill = (item: SkillMenuItem) => {
      // 光标处 "/过滤词" 替换为行内技能节点（ComposerInput 序列化回原文后
      // 自动经 onChange 写回调用方的值）
      inputRef.current?.replaceTokenWithSkill(item.name);
      onSkillPicked?.(item);
      setMenuOpen(false);
      inputRef.current?.focus();
    };

    /** ComposerInput 上报光标处 "/分词" 过滤词：null = 不在分词形态 → 收起弹层。 */
    const handleSlashToken = (tokenQuery: string | null) => {
      if (!menuOpen) {
        return;
      }
      if (tokenQuery === null) {
        setMenuOpen(false);
        return;
      }
      setQuery(tokenQuery);
    };

    const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
      const composing = event.nativeEvent.isComposing;
      // 弹层打开期间：↑↓ 移动高亮（首尾循环）、Enter/Tab 选中、Esc 放弃并删
      // 当前未确认 "/过滤词" 分词、空格放弃但保留文本（用户可能就想输入 /
      // 开头的路径，如 /etc/hosts）
      if (menuOpen && !composing) {
        if (event.key === "ArrowDown") {
          event.preventDefault();
          setActive((index) =>
            moveSkillActive(index, 1, filteredSkillItems.length),
          );
          return;
        }
        if (event.key === "ArrowUp") {
          event.preventDefault();
          setActive((index) =>
            moveSkillActive(index, -1, filteredSkillItems.length),
          );
          return;
        }
        // ⇧⏎ 不当选候选：放行给换行分支（Issue #74，此前 Shift+Enter 会被
        // 当成"选中候选"插入技能标签或不产生任何效果）
        if (event.key === "Tab" || (event.key === "Enter" && !event.shiftKey)) {
          event.preventDefault();
          const item = filteredSkillItems[active];
          if (item) {
            pickSkill(item);
          }
          return;
        }
        if (event.key === "Escape") {
          event.preventDefault();
          closeMenu(true);
          return;
        }
        if (event.key === " ") {
          setMenuOpen(false);
          return;
        }
      }
      // 触发（v2 定稿）：光标处于分词边界（文本起点或空白之后）键入 / 即弹层，
      // 消息正文中途也能触发；slashEnabled=false 不弹层（编排模式由模板步骤
      // 约定承载）；不拦截按键，让 / 正常落入编辑器
      if (
        event.key === "/" &&
        slashEnabled &&
        !composing &&
        inputRef.current?.caretAtTokenBoundary()
      ) {
        setMenuOpen(true);
        setQuery("");
        setActive(0);
        return;
      }
      if (event.key === "Enter" && !event.shiftKey && !composing && onEnter) {
        event.preventDefault();
        onEnter();
      }
    };

    // 点击弹层外 = 关闭弹层、文本保留（不打断思路）；弹层渲染在输入盒内部，
    // 点盒内（含行动区）不算外点
    useEffect(() => {
      if (!menuOpen) {
        return;
      }
      const onPointerDown = (event: PointerEvent) => {
        if (
          rootRef.current &&
          !rootRef.current.contains(event.target as Node)
        ) {
          setMenuOpen(false);
        }
      };
      document.addEventListener("pointerdown", onPointerDown);
      return () => document.removeEventListener("pointerdown", onPointerDown);
    }, [menuOpen]);

    return (
      <div ref={rootRef} className={styles.root}>
        {menuOpen && (
          <SkillMenu
            groups={skillGroups}
            activeIndex={active}
            total={filteredSkillItems.length}
            note={`${filteredSkillItems.length} skills · ↑↓ to choose · ⏎ to confirm · esc to close`}
            emptyMessage={
              skillItems.length === 0 ? "No skills available from the current provider" : "No matching skills"
            }
            onPick={pickSkill}
          />
        )}
        <ComposerInput
          ref={inputRef}
          value={value}
          skillNames={skillNames}
          placeholder={placeholder}
          ariaLabel={ariaLabel}
          menuOpen={menuOpen}
          activeDescendant={
            menuOpen && filteredSkillItems.length > 0
              ? `skill-option-${active}`
              : undefined
          }
          onChange={onChange}
          onKeyDown={handleKeyDown}
          onSlashToken={handleSlashToken}
          onFocus={onFocus ?? (() => undefined)}
          onBlur={onBlur ?? (() => undefined)}
          onPickFiles={onPickFiles}
        />
        {actions ? <div className={styles.actions}>{actions}</div> : null}
      </div>
    );
  },
);
