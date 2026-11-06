// WS 应用层心跳（api.md §7 / §16 的 ping→pong）：定期发 {"frame":"ping"}，
// 让空闲连接上始终有流量——不发心跳的空闲 WS 会被系统休眠 / NAT / 反向代理
// 的空闲超时静默掐断（2026-11-06 用户反馈「终端一段时间不操作就断开且无
// 提示」的根因）。ping 发出后到下一轮 tick 还没等到对端任何回帧，判定链路
// 已死：停止心跳并回调 onDead，由通道各自处置（终端断开归因、会话通道提前
// 重连，都不必再等 TCP 自身的超时——那可能要几分钟）。
//
// 协议两端早已就绪：podium 的 ws_client.py / terminal.py 收到 ping 即回 pong，
// 前端此前从不发（client.ts 旧注释「暂不发 ping」的欠账在此补上）。
//
// 判活口径：收到对端任意帧都算链路活跃（noteActivity），不严格要求是 pong——
// 有输出流量的连接自身就在证明它活着。

/** ping 间隔：覆盖常见的 60s 反向代理空闲超时（NAT 表项一般 60–300s）。 */
export const PING_INTERVAL_MS = 20_000;

/** WS 心跳器：start 后每 PING_INTERVAL_MS 发一次 ping；若上一轮 ping 之后
 *  到本轮 tick 仍未收到任何回帧（awaitingPong 没被 noteActivity 清掉），
 *  判定链路死亡。通道关闭时必须 stop，否则定时器泄漏。 */
export class WsHeartbeat {
  private timer: ReturnType<typeof setInterval> | null = null;
  private awaitingPong = false;

  /** 起跑（重复 start 先清旧定时器；重连场景反复 start 安全）。 */
  start(sendPing: () => void, onDead: () => void): void {
    this.stop();
    this.timer = setInterval(() => {
      if (this.awaitingPong) {
        // 上一轮 ping 无任何回帧：链路已死（休眠唤醒 / 断网 / 对端消失）
        this.stop();
        onDead();
        return;
      }
      this.awaitingPong = true;
      sendPing();
    }, PING_INTERVAL_MS);
  }

  /** 收到对端任意帧即调用：链路活跃，清掉待确认标记。 */
  noteActivity(): void {
    this.awaitingPong = false;
  }

  stop(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
    this.awaitingPong = false;
  }
}
