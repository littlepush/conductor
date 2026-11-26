





//


//




export const PING_INTERVAL_MS = 20_000;




export class WsHeartbeat {
  private timer: ReturnType<typeof setInterval> | null = null;
  private awaitingPong = false;


  start(sendPing: () => void, onDead: () => void): void {
    this.stop();
    this.timer = setInterval(() => {
      if (this.awaitingPong) {

        this.stop();
        onDead();
        return;
      }
      this.awaitingPong = true;
      sendPing();
    }, PING_INTERVAL_MS);
  }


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
