import { useLocation } from "react-router";

interface PlaceholderPageProps {
  /** 区块标题（设计稿里的英文大写导航名，如 APPEARANCE） */
  title: string;
  /** 设计稿编号（如 S3），写在标题旁做对照 */
  designRef: string;
  /** 补充说明（可选） */
  note?: string;
}

/** 设置中心占位页的共用骨架：只显示标题与当前路由。 */
export function PlaceholderPage({ title, designRef, note }: PlaceholderPageProps) {
  const location = useLocation();

  return (
    <section className="placeholder-page">
      <p className="placeholder-kicker">
        {designRef} · SETTINGS
      </p>
      <h1 className="placeholder-title">{title}</h1>
      <code className="placeholder-route">{location.pathname}</code>
      <p className="placeholder-note">
        {note ?? "Placeholder page. The full UI arrives in the WebUI phase."}
      </p>
    </section>
  );
}
