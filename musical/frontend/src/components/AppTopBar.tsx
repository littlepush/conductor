import type { ReactNode } from "react";

import { LogoMark17 } from "./logo/LogoMark17";
import styles from "./AppTopBar.module.css";

// 全局顶栏（navigation.md「S2 顶栏」）：S2 任务执行台与 S3 设置中心共用同一规格，
// 保证两页跳转时顶栏不跳变（走查问题 1，U10 改版定标）。
// Logo 三件套（Mark17 + CONDUCTOR + / podium 版本号）为共享部分；
// 中段（S3 面包屑）与右侧动作（S2 在线徽章 + 调色板 / 终端 / 设置，S3 × 关闭）
// 由调用方以插槽传入——S3 顶栏只保留 Logo + 面包屑 + ×，不重复在线状态、皮肤。

interface AppTopBarProps {
  /** 版本号文本：探活成功 "/ podium v0.1.0"，失败退化为 "/ podium"。 */
  versionText: string;
  /** 顶栏中段插槽（S3 面包屑；S2 不传）。 */
  middle?: ReactNode;
  /** 顶栏右侧动作区插槽。 */
  actions?: ReactNode;
}

export function AppTopBar({ versionText, middle, actions }: AppTopBarProps) {
  return (
    <header className={styles.topbar}>
      <div className={styles.brand}>
        <span className={styles.logo}>
          <LogoMark17 />
        </span>
        <span className={styles.brandName}>CONDUCTOR</span>
        <span className={styles.version}>{versionText}</span>
      </div>
      {middle}
      <div className={styles.spacer} />
      <div className={styles.actions}>{actions}</div>
    </header>
  );
}
