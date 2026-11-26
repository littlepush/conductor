



const lastSeen = new Map<string, number>();


export function markServerSeen(serverId: string, ts: number = Date.now()): void {
  lastSeen.set(serverId, ts);
}


export function getLastSeen(serverId: string): number | null {
  return lastSeen.get(serverId) ?? null;
}
