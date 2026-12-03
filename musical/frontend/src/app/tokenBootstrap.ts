









import { loadServers, saveServers } from "../lib/storage/servers";
import { makeLocalServer } from "../stores/servers";


const LOCAL_SERVER_ID = "srv_local";


export function readTokenParam(search: string): string | null {
  const token = new URLSearchParams(search).get("token");
  return token ? token : null;
}


export function applyTokenToLocalServer(token: string): void {
  const servers = loadServers();
  const index = servers.findIndex((server) => server.id === LOCAL_SERVER_ID);
  const local = { ...makeLocalServer(window.location.origin), auth: { type: "token", token } as const };
  if (index >= 0) {
    servers[index] = servers[index].baseUrl === window.location.origin
      ? { ...servers[index], auth: local.auth }
      : local;
  } else {
    servers.push(local);
  }
  saveServers(servers);
}


export function clearTokenFromAddressBar(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has("token")) {
    return;
  }
  params.delete("token");
  const query = params.toString();
  const url = window.location.pathname + (query ? `?${query}` : "") + window.location.hash;
  window.history.replaceState(null, "", url);
}


export function applyTokenBootstrap(): void {
  const token = readTokenParam(window.location.search);
  if (!token) {
    return;
  }
  applyTokenToLocalServer(token);
  clearTokenFromAddressBar();
}
