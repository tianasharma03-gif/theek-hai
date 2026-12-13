import workletUrl from "./capture.worklet.ts?worker&url";

export interface Mic {
  stop(): void;
}

/** Opens the microphone and streams 16 kHz PCM16 chunks (~100 ms) to onChunk. */
export async function startMic(ctx: AudioContext, onChunk: (b: ArrayBuffer) => void): Promise<Mic> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
  });
  try {
    await ctx.audioWorklet.addModule(workletUrl);
    const source = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, "capture-processor", { numberOfOutputs: 1, outputChannelCount: [1] });
    node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => onChunk(e.data);
    const mute = ctx.createGain();
    mute.gain.value = 0;
    source.connect(node);
    node.connect(mute);
    mute.connect(ctx.destination);
    return {
      stop() {
        node.port.onmessage = null;
        try { source.disconnect(); node.disconnect(); mute.disconnect(); } catch { /* ignore */ }
        stream.getTracks().forEach((t) => t.stop());
      },
    };
  } catch (e) {
    stream.getTracks().forEach((t) => t.stop());
    throw e;
  }
}
