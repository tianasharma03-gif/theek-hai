import type { ServerMsg } from "../types";
import { PcmPlayer } from "./player";
import { startMic, type Mic } from "./mic";

export interface SessionHandlers {
  onMessage(m: ServerMsg): void;
  /** Socket closed or failed without an "ended" message. */
  onDropped(): void;
  onMicProblem(): void;
}

export interface CallSessionLike {
  end(): void;
  /** Free everything. Safe to call more than once. */
  close(): void;
}

/** One live call: socket, microphone, playback. Must be created inside a tap. */
export class CallSession implements CallSessionLike {
  private ws: WebSocket | null = null;
  private ctx: AudioContext | null = null;
  private player: PcmPlayer | null = null;
  private mic: Mic | null = null;
  private closed = false;
  private endedByServer = false;
  private endTapped = false;

  constructor(private callId: string, private h: SessionHandlers) {
    // The AudioContext must be made inside the user's tap.
    const AC = window.AudioContext ?? (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    this.ctx = new AC();
    void this.ctx.resume();
    this.player = new PcmPlayer(this.ctx);
    this.openSocket();
    void this.openMic();
  }

  private openSocket() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/call/${encodeURIComponent(this.callId)}`);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onmessage = (e) => {
      if (typeof e.data !== "string") { this.player?.push(e.data as ArrayBuffer); return; }
      let m: ServerMsg;
      try { m = JSON.parse(e.data) as ServerMsg; } catch { return; }
      if (m.type === "interrupted") this.player?.flush();
      if (m.type === "ended") {
        // The helper's goodbye may still be playing. Stop listening, let it finish, then end.
        this.endedByServer = true;
        this.mic?.stop();
        const wait = this.endTapped ? 0 : Math.min(8, this.player?.remaining() ?? 0) * 1000;
        window.setTimeout(() => { if (!this.closed) this.h.onMessage(m); }, wait);
        return;
      }
      this.h.onMessage(m);
    };
    ws.onclose = () => {
      if (this.closed) return;
      if (this.endedByServer) return; // the "ended" timer above finishes the call
      this.close();
      this.h.onDropped();
    };
    ws.onerror = () => { /* close follows */ };
  }

  private async openMic() {
    try {
      const ctx = this.ctx;
      if (!ctx) return;
      const mic = await startMic(ctx, (buf) => {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(buf);
      });
      if (this.closed) { mic.stop(); return; }
      this.mic = mic;
    } catch {
      if (!this.closed) this.h.onMicProblem();
    }
  }

  end(): void {
    this.endTapped = true;
    this.player?.flush();
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      try { this.ws.send(JSON.stringify({ type: "end" })); } catch { /* ignore */ }
    }
    // Give the server a moment to say "ended", then close for certain.
    window.setTimeout(() => { if (!this.closed) { this.endedByServer = true; this.close(); this.h.onMessage({ type: "ended" }); } }, 2500);
  }

  close(): void {
    if (this.closed) return;
    this.closed = true;
    this.mic?.stop();
    this.mic = null;
    this.player?.close();
    this.player = null;
    if (this.ws) {
      this.ws.onmessage = null;
      this.ws.onclose = null;
      try { this.ws.close(); } catch { /* ignore */ }
      this.ws = null;
    }
    if (this.ctx && this.ctx.state !== "closed") void this.ctx.close();
    this.ctx = null;
  }
}
