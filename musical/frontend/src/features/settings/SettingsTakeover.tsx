// 设置中心全屏覆盖层（2026-11-03 用户反馈：进出设置不再关闭/卸载会话）：
// 与 <SessionConsolePage /> 渲染在同一个 Outlet 分支元素里（router 的
// /settings/* 分支），覆盖层盖住控制台；× 关闭后设置子路由退场、控制台
// 原样恢复。SettingsShell 自带顶栏 / 左导航 / × 回 S2。
import { SettingsShell } from "./SettingsShell";
import styles from "./SettingsShell.module.css";

export function SettingsTakeover() {
  return (
    <div className={styles.takeover}>
      <SettingsShell />
    </div>
  );
}
