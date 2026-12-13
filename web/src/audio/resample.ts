/**
 * Streaming resampler to 16 kHz PCM16 mono. Uses area averaging (a box
 * low-pass) so downsampling from 44.1 or 48 kHz does not alias badly.
 * Pure code: also used inside the AudioWorklet.
 */
export class Resampler {
  private ratio: number;
  private acc = 0;
  private phase = 0;
  private out: number[] = [];

  constructor(readonly inRate: number, readonly outRate = 16000, readonly chunkSamples = 1600) {
    this.ratio = inRate / outRate;
  }

  /** Feed float samples; returns zero or more complete Int16 chunks. */
  push(input: ArrayLike<number>): Int16Array[] {
    const chunks: Int16Array[] = [];
    const ratio = this.ratio;
    for (let i = 0; i < input.length; i++) {
      const x = input[i];
      let remaining = 1;
      while (remaining > 1e-9) {
        const need = ratio - this.phase;
        const take = need < remaining ? need : remaining;
        this.acc += x * take;
        this.phase += take;
        remaining -= take;
        if (this.phase >= ratio - 1e-9) {
          this.out.push(this.acc / ratio);
          this.acc = 0;
          this.phase = 0;
          if (this.out.length >= this.chunkSamples) chunks.push(this.takeChunk());
        }
      }
    }
    return chunks;
  }

  private takeChunk(): Int16Array {
    const part = this.out.splice(0, this.chunkSamples);
    return floatToPcm16(part);
  }
}

export function floatToPcm16(f: ArrayLike<number>): Int16Array {
  const o = new Int16Array(f.length);
  for (let i = 0; i < f.length; i++) {
    const s = Math.max(-1, Math.min(1, f[i]));
    o[i] = s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff);
  }
  return o;
}

export function pcm16ToFloat(bytes: Uint8Array): Float32Array<ArrayBuffer> {
  const n = Math.floor(bytes.length / 2);
  const view = new DataView(bytes.buffer, bytes.byteOffset, n * 2);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}
