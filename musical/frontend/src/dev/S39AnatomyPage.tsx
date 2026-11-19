import { Icon } from "../components/icons";
import { useFixture } from "../lib/fixture";
import { WEBROOT_SAVED_TOAST, WebRootSection } from "../pages/settings/DebugPage";
import styles from "./S39Anatomy.module.css";

// S3.9.1 四态解剖壳（仅 DEV 构建，#/_dev/page/s3-9；基准图
// designs/web/screens/S3.9.1-debug-states.png）：SAVED（✓ 轻提示）/
// CANDIDATES（目录候选浮层）/ SUBMITTING（提交中两个按钮禁用）/
// SAVE FAILED（400 错误保留输入）。四个面板复用 DebugPage 的
// WebRootSection（compact 窄面板版式），数据静态。

const NOOP = () => undefined;

const STARTUP = "/Applications/Conductor.app/Contents/Resources/musical";

const CANDIDATE_DIRS = [
  "/srv/musical/build-a",
  "/srv/musical/build-b",
  "/srv/musical/build-beta",
];

const SAVE_FAILED_ERROR = "bad_request · path is not an existing directory: /tmp/nope";

type Tone = "ok" | "info" | "warn" | "err";

export function S39AnatomyPage() {
  const fx = useFixture("s3-9-1");
  if (fx.kind === "loading") return null;

  return (
    <div className={styles.sheet}>
      <Panel label="SAVED" tone="ok">
        <WebRootSection
          compact
          currentDir="/srv/musical/build-b"
          startupDir={STARTUP}
          input="/srv/musical/build-b"
          onInputChange={NOOP}
          saveError={null}
          submitting={false}
          actionsDisabled={false}
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
        <div className={styles.toast}>
          <Icon name="check" size={12} className={styles.toastIcon} />
          {WEBROOT_SAVED_TOAST}
        </div>
      </Panel>

      <Panel label="CANDIDATES" tone="info">
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input="/srv/musical/b"
          onInputChange={NOOP}
          saveError={null}
          submitting={false}
          actionsDisabled={false}
          completionDirs={CANDIDATE_DIRS}
          completionDismissed={false}
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>

      <Panel label="SUBMITTING" tone="warn">
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input={STARTUP}
          onInputChange={NOOP}
          saveError={null}
          submitting
          actionsDisabled={false}
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>

      <Panel label="SAVE FAILED" tone="err">
        <WebRootSection
          compact
          currentDir={STARTUP}
          startupDir={STARTUP}
          input="/tmp/nope"
          onInputChange={NOOP}
          saveError={SAVE_FAILED_ERROR}
          submitting={false}
          actionsDisabled={false}
          completionDirs={null}
          completionDismissed
          onPickDir={NOOP}
          onSave={NOOP}
          onReset={NOOP}
        />
      </Panel>
    </div>
  );
}

function Panel({ label, tone, children }: { label: string; tone: Tone; children: React.ReactNode }) {
  return (
    <section className={styles.panel}>
      <header className={styles.panelHead}>
        <span className={`${styles.dot} ${styles[tone]}`} />
        <span className={styles.panelLabel}>{label}</span>
      </header>
      {children}
    </section>
  );
}
