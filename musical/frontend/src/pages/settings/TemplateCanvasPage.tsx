import { useParams } from "react-router";

import { PlaceholderPage } from "../PlaceholderPage";

/** S3.3 设置 - 编排画布（模板编辑器），占位；显示当前模板名。 */
export function TemplateCanvasPage() {
  const { name } = useParams();
  return (
    <PlaceholderPage
      title="TEMPLATE EDITOR"
      designRef="S3.3"
      note={
        name
          ? `Editing template "${name}". The canvas arrives in the WebUI phase.`
          : "New template canvas. The editor arrives in the WebUI phase."
      }
    />
  );
}
