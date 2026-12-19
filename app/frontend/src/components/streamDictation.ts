// Live dictation over WebSocket /voice/ws (relay to Sarvam realtime speech-to-text).
// The microphone is turned into 16 kHz mono 16-bit PCM in an AudioWorklet and sent in 100 ms frames.
// If anything here fails to open, the caller falls back to the phrase-by-phrase /voice/stt path.

export type StreamEvents = {
  onPartial: (text: string) => void; // words so far in the current phrase: replaces the previous partial
  onFinal: (text: string) => void; // the finished phrase
  onError: (code: string, fatal: boolean) => void;
  onEnd: (reason: string) => void; // the session is over (the server closed it, or stop() finished)
};

export type StreamHandle = { stop: () => void; cancel: () => void };

export const streamingSupported = () =>
  typeof WebSocket !== "undefined" &&
  typeof AudioWorkletNode !== "undefined" &&
  typeof Blob !== "undefined";

// Runs on the audio thread. Linear resampling to 16 kHz, 16-bit samples, 1600 per message (100 ms).
const WORKLET = `
class Pcm16 extends AudioWorkletProcessor {
  constructor() {
    super();
    this.q = [];
    this.t = 0;
    this.ratio = sampleRate / 16000;
    this.out = new Int16Array(1600);
    this.n = 0;
    this.port.onmessage = (e) => {
      if (e.data === "flush" && this.n > 0) { this.port.postMessage(this.out.slice(0, this.n).buffer); this.n = 0; }
    };
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) this.q.push(ch[i]);
    while (this.t + 1 < this.q.length) {
      const i = Math.floor(this.t), f = this.t - i;
      const s = Math.max(-1, Math.min(1, this.q[i] * (1 - f) + this.q[i + 1] * f));
      this.out[this.n++] = s < 0 ? s * 32768 : s * 32767;
      this.t += this.ratio;
      if (this.n === 1600) { this.port.postMessage(this.out.buffer.slice(0)); this.n = 0; }
    }
    const drop = Math.floor(this.t);
    if (drop > 0) { this.q.splice(0, drop); this.t -= drop; }
    return true;
  }
}
registerProcessor("pcm16", Pcm16);
`;

const OPEN_TIMEOUT_MS = 5000;
const STOP_TIMEOUT_MS = 5000;
const FLUSH_MS = 150; // time given to the worklet to hand over its last partial frame on stop
const MAX_QUEUED_FRAMES = 40; // 4 s of audio kept while the socket is still opening

/** Opens the socket and the audio pipe. Rejects if the live path cannot start (the caller then falls back). */
export async function openStream(
  ctx: AudioContext,
  source: MediaStreamAudioSourceNode,
  ev: StreamEvents,
): Promise<StreamHandle> {
  const url =
    (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/voice/ws";
  const ws = new WebSocket(url);
  ws.binaryType = "arraybuffer";

  const url2 = URL.createObjectURL(new Blob([WORKLET], { type: "application/javascript" }));
  let node: AudioWorkletNode | null = null;
  let sink: GainNode | null = null;
  let ready = false;
  let over = false;
  let stopping = false;
  let stopTimer = 0;
  const queue: ArrayBuffer[] = [];

  const teardownAudio = () => {
    try {
      node?.port.close();
      source.disconnect(node as AudioNode);
      node?.disconnect();
      sink?.disconnect();
    } catch {
      /* already disconnected */
    }
    node = null;
    sink = null;
  };
  const finish = (reason: string) => {
    if (over) return;
    over = true;
    window.clearTimeout(stopTimer);
    teardownAudio();
    try {
      ws.close();
    } catch {
      /* already closed */
    }
    ev.onEnd(reason);
  };

  let dead = false; // the open failed or was cancelled: a late worklet load must not build the audio pipe
  let workletReady!: Promise<void>;
  await new Promise<void>((resolve, reject) => {
    const timer = window.setTimeout(() => reject(new Error("timeout")), OPEN_TIMEOUT_MS);
    ws.onerror = () => {
      window.clearTimeout(timer);
      reject(new Error("socket"));
    };
    ws.onclose = () => {
      window.clearTimeout(timer);
      if (!ready) reject(new Error("closed"));
      else finish("closed");
    };
    ws.onmessage = (m) => {
      let d: { type?: string; text?: string; code?: string; fatal?: boolean; reason?: string };
      try {
        d = JSON.parse(m.data as string);
      } catch {
        return;
      }
      if (d.type === "ready") {
        ready = true;
        window.clearTimeout(timer);
        // open only when the audio pipe exists too, so "recording" never shows without a working microphone path
        workletReady.then(() => resolve(), () => undefined);
      } else if (d.type === "error" && !ready) {
        window.clearTimeout(timer);
        reject(new Error(d.code || "error")); // not enabled, rate limited, key missing: use the fallback
      } else if (d.type === "partial") ev.onPartial(d.text || "");
      else if (d.type === "final") ev.onFinal(d.text || "");
      else if (d.type === "error") ev.onError(d.code || "error", !!d.fatal);
      else if (d.type === "end") finish(d.reason || "done");
    };
    // build the audio pipe while the socket opens
    workletReady = ctx.audioWorklet
      .addModule(url2)
      .then(() => {
        if (over || dead || stopping) return;
        node = new AudioWorkletNode(ctx, "pcm16");
        sink = ctx.createGain();
        sink.gain.value = 0; // the node must be connected to be pulled, but nothing should be heard
        source.connect(node);
        node.connect(sink);
        sink.connect(ctx.destination);
        node.port.onmessage = (e: MessageEvent<ArrayBuffer>) => {
          if (over) return;
          if (ready && ws.readyState === WebSocket.OPEN) {
            while (queue.length) ws.send(queue.shift() as ArrayBuffer);
            ws.send(e.data);
          } else if (queue.length < MAX_QUEUED_FRAMES) queue.push(e.data);
        };
      });
    workletReady.catch(() => {
      window.clearTimeout(timer);
      reject(new Error("worklet"));
    });
  }).catch((e) => {
    dead = true;
    URL.revokeObjectURL(url2);
    teardownAudio();
    try {
      ws.close();
    } catch {
      /* already closed */
    }
    throw e;
  });
  URL.revokeObjectURL(url2);

  return {
    stop() {
      if (over || stopping) return;
      stopping = true;
      node?.port.postMessage("flush"); // the worklet sends its last partial 100 ms so the final syllable is not lost
      window.setTimeout(() => {
        if (over) return;
        teardownAudio(); // no more audio; the server sends the last phrase, then "end"
        try {
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ event: "end" }));
        } catch {
          /* closing anyway */
        }
      }, FLUSH_MS);
      stopTimer = window.setTimeout(() => finish("timeout"), STOP_TIMEOUT_MS + FLUSH_MS);
    },
    cancel() {
      if (over) return;
      dead = true;
      over = true;
      window.clearTimeout(stopTimer);
      teardownAudio();
      try {
        ws.close();
      } catch {
        /* already closed */
      }
    },
  };
}
