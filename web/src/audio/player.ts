import { pcm16ToFloat } from "./resample";

/** Gapless playback of 24 kHz PCM16 mono through a scheduled queue. */
export class PcmPlayer {
  private nextTime = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private leftover: Uint8Array | null = null;
  private gain: GainNode;

  constructor(private ctx: AudioContext, private rate = 24000, private jitter = 0.12) {
    this.gain = ctx.createGain();
    this.gain.connect(ctx.destination);
  }

  push(data: ArrayBuffer): void {
    let bytes = new Uint8Array(data);
    if (this.leftover) {
      const joined = new Uint8Array(this.leftover.length + bytes.length);
      joined.set(this.leftover);
      joined.set(bytes, this.leftover.length);
      bytes = joined;
      this.leftover = null;
    }
    if (bytes.length % 2 === 1) {
      this.leftover = bytes.slice(bytes.length - 1);
      bytes = bytes.subarray(0, bytes.length - 1);
    }
    if (!bytes.length) return;
    const samples = pcm16ToFloat(bytes);
    const buf = this.ctx.createBuffer(1, samples.length, this.rate);
    buf.copyToChannel(samples, 0);
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.gain);
    const now = this.ctx.currentTime;
    if (this.nextTime < now + 0.01) this.nextTime = now + this.jitter;
    src.start(this.nextTime);
    this.nextTime += buf.duration;
    this.sources.add(src);
    src.onended = () => this.sources.delete(src);
  }

  /** Seconds of sound still waiting to be heard. */
  remaining(): number {
    return this.sources.size ? Math.max(0, this.nextTime - this.ctx.currentTime) : 0;
  }

  /** Drop everything queued, at once. */
  flush(): void {
    for (const s of this.sources) {
      try { s.onended = null; s.stop(); } catch { /* already stopped */ }
      s.disconnect();
    }
    this.sources.clear();
    this.leftover = null;
    this.nextTime = 0;
  }

  close(): void {
    this.flush();
    this.gain.disconnect();
  }
}
