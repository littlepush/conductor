// conductor 代理入口识别（work item 288，设计文档 §8）：
// 同一份构建产物既由 podium 在 /web/ 提供，也由 conductor 在
// /p/{service_id}/web/ 前缀下代理提供。这里只做一件事：从页面 URL 的
// 路径里识别出当前是否处于代理前缀下，并取出 service_id。
// 纯函数、不碰任何全局状态，供 main.tsx 启动引导与测试使用。
//
// 路径形态（conductor 路由，设计文档 §4）：/p/{service_id}、/p/{service_id}/web、
// /p/{service_id}/web/{tail}；页面只会以后两种装载。service_id 是 conductor
// 生成的 UUID（小写 8-4-4-4-12 十六进制），识别时按这个形态校验，
// 避免把恰好叫 /p/xxx/web 的其他路径误判成代理入口。

/** 代理入口信息：service_id 来自 URL，其余由调用方拼装。 */
export interface ProxyEntry {
  readonly serviceId: string;
}

/** UUID（8-4-4-4-12 十六进制，大小写不敏感）形态。 */
const SERVICE_ID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** 页面路径形态：/p/{service_id}/web 或 /p/{service_id}/web/…。 */
const PROXY_PATH_PATTERN = /^\/p\/([^/]+)\/web(?:\/.*)?$/;

/**
 * 识别代理入口：路径落在某个服务的 /p/{id}/web/ 前缀下时返回其 service_id，
 * 本地入口（/web/、/ 等）与形态不符的路径返回 null。
 */
export function detectProxyEntry(pathname: string): ProxyEntry | null {
  const match = PROXY_PATH_PATTERN.exec(pathname);
  if (!match) {
    return null;
  }
  const serviceId = match[1];
  return SERVICE_ID_PATTERN.test(serviceId) ? { serviceId } : null;
}

/** 代理服务器条目的固定 id 前缀：srv_p_ + service_id，跨刷新稳定。 */
export function proxyServerId(serviceId: string): string {
  return `srv_p_${serviceId}`;
}

/** 代理服务器的 baseUrl：当前来源 + /p/{service_id}（设计文档 §8）。 */
export function proxyBaseUrl(origin: string, serviceId: string): string {
  return `${origin}/p/${serviceId}`;
}
