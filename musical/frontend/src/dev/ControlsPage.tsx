import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { Button } from "../components/Button";
import { Chip } from "../components/Chip";
import { ConfirmModal } from "../components/ConfirmModal";
import { Drawer } from "../components/Drawer";
import { IconButton } from "../components/IconButton";
import { Input } from "../components/Input";
import { Link } from "../components/Link";
import { Modal } from "../components/Modal";
import { ScrollViewport } from "../components/ScrollViewport";
import { Select, type SelectOption } from "../components/Select";
import { Tabs } from "../components/Tabs";
import { Tooltip } from "../components/Tooltip";
import { DENSITIES, SKINS, useUiStore } from "../stores/ui";
import { applyFixtureMode } from "../lib/fixture";
import styles from "./ControlsPage.module.css";

// #/_dev/controls：控件库全状态预览页（仅 DEV 构建注册）。
// 对照 S0.3 定稿图逐状态核对：按钮三变体、下拉三态、输入框五态、文字五类、
// 边框圆角八档、tab、chip、图标按钮四态、链接、滚动条行为、
// Modal / Drawer / 危险确认弹窗（ConfirmModal）/ Tooltip，以及皮肤 × 密度切换。

const PROVIDER_OPTIONS: SelectOption[] = [
  { value: "opencode", label: "opencode" },
  { value: "claude", label: "claude" },
  { value: "kimi", label: "kimi" },
  { value: "codex", label: "codex（未安装）", disabled: true },
];

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={styles.section}>
      <div className={styles.sectionTitle}>{title}</div>
      {children}
    </div>
  );
}

function Cell({ caption, children }: { caption: string; children: ReactNode }) {
  return (
    <div className={styles.cell}>
      {children}
      <span className={styles.caption}>{caption}</span>
    </div>
  );
}

function SkinDensityBar() {
  const skin = useUiStore((s) => s.skin);
  const density = useUiStore((s) => s.density);
  const setSkin = useUiStore((s) => s.setSkin);
  const setDensity = useUiStore((s) => s.setDensity);
  return (
    <div className={styles.row}>
      {SKINS.map((s) => (
        <Button key={s} variant={s === skin ? "primary" : "ghost"} onClick={() => setSkin(s)}>
          {s.toUpperCase()}
        </Button>
      ))}
      <span style={{ width: 20 }} />
      {DENSITIES.map((d) => (
        <Button key={d} variant={d === density ? "primary" : "ghost"} onClick={() => setDensity(d)}>
          {d.toUpperCase()}
        </Button>
      ))}
    </div>
  );
}

export function ControlsPage() {
  useEffect(() => applyFixtureMode(), []);

  const [selectValue, setSelectValue] = useState<string | null>("opencode");
  const [inputValue, setInputValue] = useState("~/Projects/con");
  const [tab, setTab] = useState("blank");
  const [modalOpen, setModalOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <div className={styles.page}>
      <Section title="SKIN / DENSITY 皮肤与密度（切换即时生效）">
        <SkinDensityBar />
      </Section>

      <Section title="BUTTON 按钮">
        <div className={styles.row}>
          <Cell caption="primary · default（悬浮看 hover）">
            <Button variant="primary">SEND</Button>
          </Cell>
          <Cell caption="primary · disabled（无 hover）">
            <Button variant="primary" disabled>
              SEND
            </Button>
          </Cell>
          <Cell caption="ghost · default">
            <Button variant="ghost">取消</Button>
          </Cell>
          <Cell caption="ghost · disabled">
            <Button variant="ghost" disabled>
              取消
            </Button>
          </Cell>
          <Cell caption="danger · default">
            <Button variant="danger">删除</Button>
          </Cell>
          <Cell caption="danger · hover">
            <Button variant="danger">删除</Button>
          </Cell>
        </div>
      </Section>

      <Section title="SELECT 下拉选择器">
        <div className={styles.row}>
          <Cell caption="closed / focus 打开中 / disabled">
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              style={{ width: 200 }}
            />
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              disabled
              style={{ width: 200 }}
            />
          </Cell>
          <Cell caption="面板：default / hover / selected / disabled（点开看条目态）">
            <Select
              value={selectValue}
              options={PROVIDER_OPTIONS}
              onChange={setSelectValue}
              style={{ width: 200 }}
            />
          </Cell>
        </div>
      </Section>

      <Section title="INPUT 输入框">
        <div className={styles.row}>
          <Cell caption="default · placeholder">
            <Input value="" onChange={() => undefined} placeholder="输入…" style={{ width: 200 }} />
          </Cell>
          <Cell caption="filled / focus">
            <Input value={inputValue} onChange={setInputValue} placeholder="输入…" style={{ width: 200 }} />
          </Cell>
          <Cell caption="error · bad_request">
            <Input
              value="/nonexist"
              onChange={() => undefined}
              error="workdir 不存在"
              style={{ width: 200 }}
            />
          </Cell>
          <Cell caption="disabled">
            <Input value="~/locked" onChange={() => undefined} disabled style={{ width: 200 }} />
          </Cell>
        </div>
      </Section>

      <Section title="LABEL / TEXT 文字">
        <div className={styles.row}>
          <Cell caption="字段标签 · mono 9.5 dim ls1">
            <span className="text-field-label">PROVIDER</span>
          </Cell>
          <Cell caption="区块标题 · mono 10 700 secondary ls2">
            <span className="text-section-title">TURN</span>
          </Cell>
          <Cell caption="正文 · Inter 13 primary lh1.6">
            <span className="text-body">消息正文示例文本</span>
          </Cell>
          <Cell caption="辅助/来源注 · mono 9 dim">
            <span className="text-note">items 为引用，存于 podium 服务器</span>
          </Cell>
          <Cell caption="数据值 · mono 11 primary">
            <span className="text-data">sess-8F3K2A</span>
          </Cell>
        </div>
      </Section>

      <Section title="BORDER & RADIUS 边框与圆角">
        <div className={styles.row}>
          <Cell caption="面板分隔 · 输入默认">
            <div className={styles.sampleBox} />
          </Cell>
          <Cell caption="浮层 · 强调">
            <div className={`${styles.sampleBox} ${styles.strong}`} />
          </Cell>
          <Cell caption="focus · 选中">
            <div className={`${styles.sampleBox} ${styles.focus}`} />
          </Cell>
          <Cell caption="错误">
            <div className={`${styles.sampleBox} ${styles.error}`} />
          </Cell>
          <Cell caption="r3 · 行/小块">
            <div className={`${styles.sampleBox} ${styles.r3}`} />
          </Cell>
          <Cell caption="r8 · 页面卡">
            <div className={`${styles.sampleBox} ${styles.r8}`} />
          </Cell>
          <Cell caption="r14 · 胶囊 chip">
            <div className={`${styles.sampleBox} ${styles.r14}`} />
          </Cell>
        </div>
      </Section>

      <Section title="TAB / CHIP">
        <div className={styles.row}>
          <Cell caption="tab · active | inactive">
            <Tabs
              tabs={[
                { key: "blank", label: "新建空白" },
                { key: "history", label: "打开历史" },
              ]}
              active={tab}
              onChange={setTab}
            />
          </Cell>
          <Cell caption="chip · selected | default | disabled">
            <div className={styles.row}>
              <Chip label="local" selected dot="ok" />
              <Chip label="devbox" dot="ok" />
              <Chip label="gpu-01" dot="err" disabled />
            </div>
          </Cell>
        </div>
      </Section>

      <Section title="ICON BUTTON 图标按钮">
        <div className={styles.row}>
          <Cell caption="default · dim">
            <IconButton icon="mic" label="Voice input" />
          </Cell>
          <Cell caption="hover · secondary">
            <IconButton icon="mic" label="Voice input" />
          </Cell>
          <Cell caption="danger · err">
            <IconButton icon="trash-2" danger label="Delete" />
          </Cell>
          <Cell caption="disabled · 40%">
            <IconButton icon="mic" label="Voice input" disabled />
          </Cell>
          <Cell caption="危险确认 · ConfirmModal 弹窗">
            <IconButton icon="trash-2" danger label="Delete" onClick={() => setConfirmOpen(true)} />
          </Cell>
        </div>
      </Section>

      <Section title="LINK 链接">
        <div className={styles.row}>
          <Cell caption="default · accent / hover · underline">
            <Link>查看全部模板 →</Link>
          </Cell>
          <Cell caption="链接行 · 列表行 hover 提亮">
            <span className={styles.wide} style={{ background: "var(--accent-soft)", borderRadius: 3, padding: "7px 10px", display: "inline-flex", alignItems: "center", gap: 8 }}>
              <Link>dev-pipeline</Link>
              <span style={{ color: "var(--accent)", display: "inline-flex" }}>
                →
              </span>
            </span>
          </Cell>
        </div>
      </Section>

      <Section title="SCROLLBAR 滚动条（滚动或悬停时淡入，停止约 1s 淡出）">
        <div className={styles.row}>
          <Cell caption="ScrollViewport：滚动 / 悬停 / 拖拽拇指">
            <div className={styles.scrollDemo}>
              <ScrollViewport>
                {[240, 290, 200, 260, 150, 230, 280, 210, 160, 250].map((w, i) => (
                  <div key={i} style={{ padding: "4px 0" }}>
                    <div className={styles.scrollContentBar} style={{ width: w }} />
                  </div>
                ))}
              </ScrollViewport>
            </div>
          </Cell>
        </div>
      </Section>

      <Section title="OVERLAY 浮层">
        <div className={styles.row}>
          <Cell caption="Modal（scrim 遮罩）">
            <Button variant="ghost" onClick={() => setModalOpen(true)}>
              打开弹窗
            </Button>
          </Cell>
          <Cell caption="Drawer（scrim-soft 背板）">
            <Button variant="ghost" onClick={() => setDrawerOpen(true)}>
              打开抽屉
            </Button>
          </Cell>
          <Cell caption="Tooltip">
            <Tooltip content="palette · switch skin">
              <IconButton icon="palette" label="Skin" />
            </Tooltip>
          </Cell>
        </div>
      </Section>

      <Section title="SYNTAX 语法高亮（颜色全部复用皮肤变量）">
        <div className={styles.syntaxRow}>
          <span className={styles.syntaxKeyword}>import</span>
          <span className={styles.syntaxString}>"hono"</span>
          <span className={styles.syntaxType}>Hono</span>
          <span className={styles.syntaxComment}>// note comment</span>
          <span className={styles.syntaxDefault}>meta</span>
          <span className={styles.syntaxPunct}>{`{ }`}</span>
          <span>punct</span>
        </div>
      </Section>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title="NEW SESSION"
        footer={
          <>
            <Button variant="ghost" onClick={() => setModalOpen(false)}>
              取消
            </Button>
            <Button variant="primary" onClick={() => setModalOpen(false)}>
              CREATE
            </Button>
          </>
        }
      >
        <span className="text-body">弹窗内容区（Body）。</span>
      </Modal>

      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)}>
        <div style={{ padding: 18 }}>
          <span className="text-section-title">FILE VIEWER</span>
          <p className="text-body">抽屉内容区。</p>
        </div>
      </Drawer>

      <ConfirmModal
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        title="DELETE ITEM"
        onConfirm={() => undefined}
      >
        危险确认弹窗演示：Esc / 点遮罩 / Cancel 取消，Delete 确认执行。
      </ConfirmModal>
    </div>
  );
}
