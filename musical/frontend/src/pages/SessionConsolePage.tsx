import { useLocation, useParams } from "react-router";

/**
 * S2 任务执行台占位页。
 *
 * 两条路由共用本组件：
 * - `#/`：S2.4 空白 draft 空态（没有选中会话）；
 * - `#/session/:sid`：显示会话标识，后续接 `/api/sessions/{sid}`。
 */
export function SessionConsolePage() {
  const { sid } = useParams();
  const location = useLocation();

  return (
    <section className="placeholder-page">
      <p className="placeholder-kicker">TASK CONSOLE</p>
      <h1 className="placeholder-title">
        {sid ? `SESSION ${sid}` : "NEW SESSION"}
      </h1>
      <code className="placeholder-route">{location.pathname}</code>
      <p className="placeholder-note">
        {sid
          ? "Session console placeholder. The full message timeline arrives in the WebUI phase."
          : "Blank draft state (S2.4). Pick a session to load it here."}
      </p>
    </section>
  );
}
