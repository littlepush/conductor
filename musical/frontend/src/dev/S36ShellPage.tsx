import { useEffect } from "react";

import { Icon } from "../components/icons";
import { LogoMark17 } from "../components/logo/LogoMark17";
import { applyFixtureMode } from "../lib/fixture";
import { FIXTURE_ABOUT } from "./fixtures";
import styles from "./S36ShellPage.module.css";

// S3.6 静态壳：像素对比定标用的最简页面（方案 §4.7-4，U1 只为定标搭建，
// fixture 驱动，非正式交付；正式 About 页与真实 health 数据在 U3 实现）。
// 布局逐值对照设计稿 S3.6 定稿图，内容取 fixture 固定数据。

const NAV_ITEMS = ["APPEARANCE", "SERVERS", "TEMPLATES", "PROVIDERS", "STORAGE", "ABOUT"];

export function S36ShellPage() {
  useEffect(() => applyFixtureMode(), []);

  return (
    <div className={styles.page} data-visual>
      <div className={styles.topbar}>
        <div className={styles.logo}>
          <LogoMark17 />
          <span className={styles.logoWord}>CONDUCTOR</span>
          <span className={styles.logoSub}>/ podium v{FIXTURE_ABOUT.version}</span>
        </div>
        <div className={styles.crumb}>
          <Icon name="server" size={11} />
          <span className={styles.crumbPath}>settings / about</span>
        </div>
        <div className={styles.spacer} />
        <span className={styles.close}>
          <Icon name="x" size={15} />
        </span>
      </div>
      <div className={styles.body}>
        <div className={styles.nav}>
          <div className={styles.navLabel}>SETTINGS</div>
          {NAV_ITEMS.map((item) => (
            <div key={item} className={`${styles.navItem} ${item === "ABOUT" ? styles.active : ""}`}>
              {item}
            </div>
          ))}
        </div>
        <div className={styles.content}>
          <div className={styles.title}>ABOUT</div>
          <div className={styles.versionCard}>
            <div className={styles.versionMain}>CONDUCTOR web · v{FIXTURE_ABOUT.version}</div>
            <div className={styles.versionSub}>
              expects report protocol {FIXTURE_ABOUT.protocol} · compatible with protocol-1 podium
            </div>
          </div>
          <div className={styles.readme}>
            <div className={styles.readmeTitle}>FROM README</div>
            <p className={styles.readmeP1}>
              一个串联多个 Agent 来编排 workflow（工作流）的项目。它把不同的 Agent
              组织起来，在统一的编排下合作与竞争，最终完成用户交付的任务。
            </p>
            <p className={styles.readmeP2}>
              Conductor（指挥家）——就像乐团指挥一样，它不亲自演奏每种乐器，而是协调所有
              Agent，让它们按编排好的流程协同工作。podium = 指挥台（本地 server），baton =
              指挥棒（agent wrapper）。
            </p>
          </div>
        </div>
      </div>
    </div>
  );
}
