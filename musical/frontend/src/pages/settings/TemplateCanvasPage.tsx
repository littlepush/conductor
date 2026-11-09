import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams, useSearchParams } from "react-router";

import { Button } from "../../components/Button";
import {
  TemplateEditor,
  TemplateMissing,
  type CanvasFixtureState,
  type CanvasSource,
} from "../../features/settings/templates/TemplateEditor";
import type { FixtureHealth } from "../../features/settings/hooks";
import { useServersHealth } from "../../features/settings/hooks";
import { fetchMetadata } from "../../lib/api/providers";
import { getTemplate, getTemplateCanvas } from "../../lib/api/templates";
import type { MetadataEnvelope } from "../../lib/api/types";
import { useFixture } from "../../lib/fixture";
import { queryKeys } from "../../lib/query";
import { selectActiveServer, useServersStore } from "../../stores/servers";
import { NEW_TEMPLATE_ROUTE } from "./TemplatesPage";

// S3.3 编排画布（模板编辑器）路由壳：按 §3.3-② 解析服务器（?server= 缺省当前
// 服务器），加载模板（api.md §11 GET /api/templates/{name}）、画布形态
// （api.md §11.4 GET /api/templates/{name}/canvas，与模板并行；404 = 无记录，
// 编辑器走旧记忆迁移 / 自动布局）与 provider metadata（Inspector 的
// provider/agent/thought 选项源），把数据和 fixture 态交给 TemplateEditor。
// 模板不存在 → TemplateMissing 占位。

/** fixture 态（?fixture=s3-3）注入的页面数据。 */
export interface TemplateCanvasFixture {
  health: Record<string, FixtureHealth>;
  canvas: CanvasFixtureState | null;
  /** Inspector 下拉选项源（provider / agent / thought）。 */
  metadata?: MetadataEnvelope;
}

export function TemplateCanvasPage() {
  const { name } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const servers = useServersStore((s) => s.servers);
  const activeServer = useServersStore(selectActiveServer);

  const fx = useFixture<TemplateCanvasFixture>();
  const fixtureCanvas = fx.kind === "on" ? (fx.data.canvas ?? null) : null;
  const fixtureHealth = fx.kind === "on" ? (fx.data.health ?? null) : null;

  const serverId = searchParams.get("server");
  const server = servers.find((item) => item.id === serverId) ?? activeServer;
  const routeName = name ?? NEW_TEMPLATE_ROUTE;
  const isNew = routeName === NEW_TEMPLATE_ROUTE;

  const health = useServersHealth(server ? [server] : [], fixtureHealth);
  const online = (health[0]?.kind ?? "pending") === "ok";

  const templateQuery = useQuery({
    queryKey: queryKeys.template(server?.id ?? "", routeName),
    enabled: fixtureCanvas === null && online && !isNew && server !== null,
    retry: 0,
    staleTime: 5_000,
    queryFn: () => getTemplate(server!, routeName),
  });

  // 画布形态资源（api.md §11.4）：与模板并行加载；404（canvas_not_found /
  // not_found）都按「无记录」处理，编辑器走旧记忆迁移 / 自动布局
  const canvasQuery = useQuery({
    queryKey: queryKeys.templateCanvas(server?.id ?? "", routeName),
    enabled: fixtureCanvas === null && online && !isNew && server !== null,
    retry: 0,
    staleTime: 5_000,
    queryFn: () => getTemplateCanvas(server!, routeName),
  });
  // 挂载门控：模板与画布都落定（成功或 404）再进编辑器，保证初始草稿一次性算出
  const canvasSettled = isNew || fixtureCanvas !== null || canvasQuery.isSuccess || canvasQuery.isError;

  const metadataQuery = useQuery({
    queryKey: queryKeys.metadata(server?.id ?? "", undefined),
    enabled: fixtureCanvas === null && online && server !== null,
    staleTime: 30_000,
    queryFn: () => fetchMetadata(server!, undefined).then((result) => result.data),
  });

  if (!server) {
    return null;
  }

  if (fx.kind === "loading") {
    return null;
  }

  if (!online && fixtureCanvas === null) {
    return (
      <div style={{ position: "absolute", inset: 0, display: "flex", alignItems: "center", justifyContent: "center" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, fontFamily: "var(--font-mono)", fontSize: 11, color: "var(--text-dim)" }}>
          <span>
            <strong style={{ color: "var(--text-primary)" }}>{server.name.toLowerCase()} offline</strong> · template editor unavailable
          </span>
          <Button variant="ghost" onClick={() => void queryClient.invalidateQueries({ queryKey: queryKeys.health(server.id) })}>
            RETRY
          </Button>
          <Button variant="ghost" onClick={() => navigate("/settings/templates")}>
            back
          </Button>
        </div>
      </div>
    );
  }

  // fixture 态：数据全部来自注入；真实态：查询结果（画布未落定时继续等待）
  let source: CanvasSource;
  if (isNew) {
    source = { kind: "new" };
  } else if (fixtureCanvas) {
    source = { kind: "template", template: fixtureCanvas.template, canvas: null };
  } else if (templateQuery.data && canvasSettled) {
    source = { kind: "template", template: templateQuery.data, canvas: canvasQuery.data?.canvas ?? null };
  } else if (templateQuery.isError) {
    source = { kind: "missing" };
  } else {
    return null; // 载入中
  }

  if (source.kind === "missing") {
    return <TemplateMissing name={routeName} />;
  }

  return (
    <TemplateEditor
      server={server}
      routeName={routeName}
      source={source}
      metadata={fx.kind === "on" ? (fx.data.metadata ?? null) : (metadataQuery.data ?? null)}
      fixture={fixtureCanvas}
    />
  );
}
