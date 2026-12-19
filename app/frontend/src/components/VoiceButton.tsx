import { useEffect, useRef, useState } from "react";
import { Loader2, Mic } from "lucide-react";
import { micMessage, sttMessage, transcribeBlob } from "./sttClient";
import { voiceSupported } from "./useVoiceConversation";
import { openStream, streamingSupported, type StreamHandle } from "./streamDictation";

// Dictate button: tap to start, tap again to stop. While you speak, each phrase (ended by a short pause)
// is sent to POST /voice/stt (Sarvam, then Groq) and its text is appended to the chat box straight away,
// so Hindi, Hinglish and English all appear as you talk. Sarvam has no streaming API, so "live" means
// phrase by phrase. The old browser SpeechRecognition path is gone on purpose: it was Chrome-only,
// English-only and hid its errors.

const SEG_MAX_MS = 25000; // hard limit for one phrase (Sarvam allows 30 s per request)
const SOFT_CUT_MS = 12000; // after this long, the next tiny dip in speech ends the phrase, so cuts rarely land mid-word
const TOTAL_MAX_MS = 600000; // runaway guard only: someone talking non-stop is never cut before this
const IDLE_FIRST_MS = 10000; // mic opened by accident and nobody spoke: close after this
const IDLE_AFTER_SPEECH_MS = 20000; // quiet this long after speaking: close
const DRAFT_EVERY_MS = 1600; // while a phrase is going on, re-send what was said so far this often (live text)
const MIN_MS = 400; // shorter than this is a stray tap
const PAUSE_MS = 800; // this much quiet after speech ends a phrase
const VOICE_RMS = 0.012; // quiet microphones still count as speech above this
const SILENT_ROTATE_MS = 4000; // a clip with no speech is thrown away this often, so a long wait stays short
const TRANSCRIBE_TIMEOUT_MS = 25000;
const BARS = [0.55, 0.9, 1, 0.8, 0.6]; // relative height of each wave bar

type Phase = "idle" | "starting" | "recording" | "transcribing";
type Seg = {
  rec: MediaRecorder;
  chunks: Blob[];
  startedAt: number;
  heard: boolean;
  lastVoice: number;
  speechStart: number;
  canDraft: boolean; // only containers that stay playable when cut short (webm, ogg)
  draftBusy: boolean;
  drafted: boolean;
  lastDraftAt: number;
  finalized: boolean; // once true, a late draft result is thrown away
};

export function VoiceButton({
  onText,
  onError,
  disabled,
  resetKey,
  onBusyChange,
}: {
  // final=false: a live draft that replaces the previous draft of the same phrase; final=true: the phrase is done
  onText: (s: string, final: boolean) => void;
  onError: (s: string) => void;
  disabled: boolean;
  resetKey?: string; // a new identity discards any recording or transcript in progress
  onBusyChange?: (busy: boolean) => void;
}) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [level, setLevel] = useState(0); // live microphone level 0..1, drives the wave bars
  const supported = voiceSupported();
  const r = useRef({
    token: 0, // bumped to invalidate any in-flight recording or transcript
    phase: "idle" as Phase,
    stream: null as MediaStream | null,
    ctx: null as AudioContext | null,
    analyser: null as AnalyserNode | null,
    seg: null as Seg | null,
    timer: 0,
    startedAt: 0,
    floor: 0,
    chain: Promise.resolve() as Promise<void>,
    pending: 0,
    delivered: 0,
    errored: false,
    finishing: false,
    aborts: new Set<AbortController>(),
    lastLevelAt: 0,
    lastVoiceAny: 0,
    everSpoke: false,
    source: null as MediaStreamAudioSourceNode | null,
    rt: null as StreamHandle | null, // live socket (word-by-word text); null means the phrase-by-phrase fallback
  }).current;
  const cb = useRef({ onText, onError, onBusyChange });
  cb.current = { onText, onError, onBusyChange };

  function setP(p: Phase) {
    r.phase = p;
    setPhase(p);
  }

  function releaseMic() {
    window.clearInterval(r.timer);
    r.timer = 0;
    r.ctx?.close().catch(() => undefined);
    r.ctx = null;
    r.analyser = null;
    r.source = null;
    r.stream?.getTracks().forEach((t) => t.stop());
    r.stream = null;
    setLevel(0);
  }

  // Drop everything: used on unmount, identity change, or when the button gets disabled mid-recording.
  function cancel() {
    r.token++;
    r.rt?.cancel();
    r.rt = null;
    r.aborts.forEach((c) => c.abort());
    r.aborts.clear();
    const seg = r.seg;
    r.seg = null;
    if (seg) {
      seg.rec.ondataavailable = null;
      seg.rec.onstop = null;
      if (seg.rec.state !== "inactive") {
        try {
          seg.rec.stop();
        } catch {
          /* already stopped */
        }
      }
    }
    r.chain = Promise.resolve();
    r.pending = 0;
    r.delivered = 0;
    r.errored = false;
    r.finishing = false;
    releaseMic();
    setP("idle");
  }

  useEffect(
    () => () => {
      cancel();
      cb.current.onBusyChange?.(false);
    },
    [], // eslint-disable-line react-hooks/exhaustive-deps
  );
  useEffect(() => {
    cancel();
  }, [resetKey]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (disabled && r.phase !== "idle") cancel();
  }, [disabled]); // eslint-disable-line react-hooks/exhaustive-deps
  const lastBusy = useRef(false);
  useEffect(() => {
    // report only real changes (idle <-> busy): moving from recording to transcribing must not look like a new dictation
    const busy = phase !== "idle";
    if (busy === lastBusy.current) return;
    lastBusy.current = busy;
    cb.current.onBusyChange?.(busy);
  }, [phase]);

  // The person is done (or the safety cap hit) and nothing is left to send: go back to idle.
  function settle(my: number) {
    if (my !== r.token || !r.finishing) return;
    if (r.pending > 0 || (r.seg && r.seg.rec.state !== "inactive")) return;
    r.finishing = false;
    r.seg = null;
    if (r.delivered === 0 && !r.errored)
      cb.current.onError("I didn't catch that. Tap the mic and speak for a moment.");
    setP("idle");
  }

  // Phrases are transcribed one after another so their text lands in spoken order.
  function enqueue(blob: Blob, mime: string, my: number) {
    r.pending++;
    r.chain = r.chain
      .then(async () => {
        if (my !== r.token) return;
        const ctl = new AbortController();
        r.aborts.add(ctl);
        let timedOut = false;
        const timer = window.setTimeout(() => {
          timedOut = true;
          ctl.abort();
        }, TRANSCRIBE_TIMEOUT_MS);
        try {
          const text = await transcribeBlob(blob, mime, ctl.signal);
          if (my !== r.token) return; // identity changed or unmounted: never deliver a late transcript
          if (text.trim()) r.delivered++;
          cb.current.onText(text.trim(), true); // an empty final still closes the phrase's draft
        } catch (e) {
          if (my !== r.token) return;
          r.errored = true;
          cb.current.onError(
            timedOut
              ? "Speech recognition timed out. Please try again."
              : sttMessage(e),
          );
        } finally {
          window.clearTimeout(timer);
          r.aborts.delete(ctl);
        }
      })
      .then(() => {
        if (my !== r.token) return;
        r.pending--;
        settle(my);
      });
  }

  function beginSegment(my: number) {
    const rec = new MediaRecorder(r.stream as MediaStream);
    const seg: Seg = {
      rec,
      chunks: [],
      startedAt: Date.now(),
      heard: !r.analyser, // without a level meter we cannot tell silence apart, so always send
      lastVoice: Date.now(),
      speechStart: Date.now(),
      canDraft: /webm|ogg/i.test(rec.mimeType || "audio/webm"),
      draftBusy: false,
      drafted: false,
      lastDraftAt: 0,
      finalized: false,
    };
    rec.ondataavailable = (ev) => {
      if (ev.data && ev.data.size) seg.chunks.push(ev.data);
    };
    rec.onstop = () => {
      if (my !== r.token) return;
      seg.finalized = true;
      const mime = rec.mimeType || "audio/webm";
      const blob = new Blob(seg.chunks, { type: mime });
      const duration = Date.now() - seg.startedAt;
      seg.chunks = [];
      if (seg.heard && duration >= MIN_MS && blob.size) enqueue(blob, mime, my);
      else if (seg.drafted) cb.current.onText("", true); // keep the last draft as is and close the phrase
      if (r.finishing && r.seg === seg) {
        releaseMic();
        settle(my);
      }
    };
    rec.start(250); // 250 ms slices, so the audio so far is always available for a live draft
    r.seg = seg;
  }

  // Live text: send what the current phrase holds so far; the result replaces the previous draft in the box.
  function sendDraft(seg: Seg, my: number) {
    const mime = seg.rec.mimeType || "audio/webm";
    const blob = new Blob(seg.chunks, { type: mime });
    if (!blob.size) return;
    seg.draftBusy = true;
    seg.lastDraftAt = Date.now();
    const ctl = new AbortController();
    r.aborts.add(ctl);
    const timer = window.setTimeout(() => ctl.abort(), TRANSCRIBE_TIMEOUT_MS);
    transcribeBlob(blob, mime, ctl.signal)
      .then((text) => {
        if (my !== r.token || seg.finalized || !text.trim()) return; // the final text of this phrase wins
        seg.drafted = true;
        cb.current.onText(text.trim(), false);
      })
      .catch(() => undefined) // a missed draft is not an error: the final text still comes
      .finally(() => {
        window.clearTimeout(timer);
        r.aborts.delete(ctl);
        seg.draftBusy = false;
      });
  }

  // Close the current phrase and open the next one on the same microphone, so no word is lost.
  function cut(my: number) {
    const old = r.seg;
    try {
      beginSegment(my);
    } catch {
      finish();
      return;
    }
    if (old && old.rec.state === "recording") old.rec.stop();
  }

  function finish() {
    if (r.finishing) return;
    r.finishing = true;
    window.clearInterval(r.timer);
    r.timer = 0;
    setLevel(0);
    setP("transcribing");
    if (r.rt) {
      // The server sends the last phrase, then "end" (handled in start()), which settles and closes the audio.
      // Switch the microphone itself off now so the browser's recording indicator goes out immediately.
      r.rt.stop();
      window.clearInterval(r.timer);
      r.timer = 0;
      r.stream?.getTracks().forEach((t) => t.stop());
      return;
    }
    const seg = r.seg;
    if (seg && seg.rec.state === "recording") {
      seg.rec.stop(); // its onstop sends the last phrase, releases the mic and settles
    } else {
      releaseMic();
      settle(r.token);
    }
  }

  function startMeter(my: number) {
    const an = r.analyser;
    if (!an) {
      // no level meter: one long phrase, ended by the tap or the length cap
      r.timer = window.setInterval(() => {
        if (Date.now() - r.startedAt > SEG_MAX_MS) finish();
      }, 500);
      return;
    }
    const buf = new Float32Array(an.fftSize);
    r.timer = window.setInterval(() => {
      if (my !== r.token || r.phase !== "recording" || r.finishing) return;
      an.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      const rms = Math.sqrt(sum / buf.length);
      const now = Date.now();
      if (now - r.startedAt < 300) r.floor = Math.max(r.floor, rms); // room noise at the start
      const seg = r.seg;
      if (rms > Math.max(VOICE_RMS, r.floor * 2.5)) {
        if (seg) {
          if (!seg.heard) seg.speechStart = now;
          seg.heard = true;
          seg.lastVoice = now;
        }
        r.lastVoiceAny = now;
        r.everSpoke = true;
      }
      if (now - r.lastLevelAt > 70) {
        r.lastLevelAt = now;
        setLevel(Math.min(1, rms * 14));
      }
      const quietFor = now - Math.max(r.lastVoiceAny, r.startedAt);
      if (now - r.startedAt > TOTAL_MAX_MS) {
        finish();
      } else if (quietFor > (r.everSpoke ? IDLE_AFTER_SPEECH_MS : IDLE_FIRST_MS)) {
        // opened by accident, or nobody has spoken for a long while: switch the microphone off
        r.errored = true;
        finish();
        cb.current.onError("Microphone turned off because it was quiet for a while. Tap the mic to dictate again.");
      } else if (
        seg &&
        ((seg.heard && now - seg.lastVoice > PAUSE_MS && now - seg.startedAt > MIN_MS) ||
          (seg.heard && now - seg.startedAt > SOFT_CUT_MS && now - seg.lastVoice > 250) ||
          (seg.heard && now - seg.startedAt > SEG_MAX_MS) ||
          (!seg.heard && now - seg.startedAt > SILENT_ROTATE_MS))
      ) {
        cut(my); // a clip with no speech is dropped by onstop, so waiting in silence costs nothing
      } else if (
        seg &&
        seg.heard &&
        seg.canDraft &&
        !seg.draftBusy &&
        now - seg.speechStart > 700 &&
        now - seg.lastDraftAt > DRAFT_EVERY_MS
      ) {
        sendDraft(seg, my);
      }
    }, 60);
  }

  async function start() {
    if (r.phase !== "idle") return;
    const my = ++r.token;
    cb.current.onError("");
    r.delivered = 0;
    r.errored = false;
    r.finishing = false;
    r.floor = 0;
    r.lastVoiceAny = 0;
    r.everSpoke = false;
    setP("starting");
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      });
    } catch (e) {
      if (my !== r.token) return;
      setP("idle");
      cb.current.onError(micMessage(e));
      return;
    }
    if (my !== r.token) {
      stream.getTracks().forEach((t) => t.stop()); // cancelled while the permission prompt was open
      return;
    }
    r.stream = stream;
    try {
      const AC =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext?: typeof AudioContext })
          .webkitAudioContext;
      if (AC) {
        const ctx = new AC();
        void ctx.resume();
        const an = ctx.createAnalyser();
        an.fftSize = 1024;
        const src = ctx.createMediaStreamSource(stream);
        src.connect(an);
        r.ctx = ctx;
        r.analyser = an;
        r.source = src;
      }
    } catch {
      r.ctx = null;
      r.analyser = null;
    }
    r.startedAt = Date.now();
    // First choice: live word-by-word text over the socket. Any failure to open falls back to phrase-by-phrase.
    if (r.ctx && r.source && streamingSupported()) {
      try {
        const handle = await openStream(r.ctx, r.source, {
          onPartial: (t) => {
            if (my !== r.token || !t.trim()) return;
            r.lastVoiceAny = Date.now(); // the server heard speech: never idle-close while words are coming
            r.everSpoke = true;
            cb.current.onText(t.trim(), false);
          },
          onFinal: (t) => {
            if (my !== r.token) return;
            if (t.trim()) r.delivered++;
            cb.current.onText(t.trim(), true);
          },
          onError: (code, fatal) => {
            if (my !== r.token) return;
            if (fatal) {
              r.errored = true;
              cb.current.onError(
                code === "inactivity_timeout"
                  ? "Microphone turned off because it was quiet for a while. Tap the mic to dictate again."
                  : "Live speech recognition stopped. Tap the mic to try again.",
              );
            }
          },
          onEnd: (reason) => {
            if (my !== r.token) return;
            if (!r.finishing) {
              // the server ended it (quiet for too long, time limit, or the connection dropped)
              r.finishing = true;
              if (reason === "idle" && !r.errored) {
                r.errored = true;
                cb.current.onError(
                  "Microphone turned off because it was quiet for a while. Tap the mic to dictate again.",
                );
              } else if (reason === "limit" && !r.errored) {
                r.errored = true;
                cb.current.onError("Dictation stopped at the 5 minute limit. Tap the mic to continue.");
              }
            }
            releaseMic();
            r.rt = null;
            settle(my);
          },
        });
        if (my !== r.token) {
          handle.cancel(); // cancelled while the socket was opening
          return;
        }
        r.rt = handle;
        setP("recording");
        startMeter(my);
        return;
      } catch {
        if (my !== r.token) return; // cancelled: nothing more to do
        r.rt = null; // the socket could not open: use the phrase-by-phrase path below
      }
    }
    try {
      beginSegment(my);
    } catch (e) {
      releaseMic();
      setP("idle");
      cb.current.onError(micMessage(e));
      return;
    }
    setP("recording");
    startMeter(my);
  }

  function toggle() {
    if (r.phase === "starting" || r.phase === "transcribing") {
      cancel(); // stuck mic request or slow transcription: let the person back out
      return;
    }
    if (r.phase === "recording") finish();
    else void start();
  }

  const recording = phase === "recording";
  const transcribing = phase === "transcribing";
  return (
    <button
      type="button"
      className={"icon-button dictate " + (recording ? "recording dictating-wave" : "")}
      disabled={disabled || !supported}
      onClick={toggle}
      title={
        !supported
          ? "Voice input needs a browser with microphone access (Chrome, Edge, Firefox or Safari on https)."
          : recording
            ? "Stop dictating"
            : phase === "starting"
              ? "Waiting for the microphone (tap to cancel)"
              : transcribing
                ? "Transcribing (tap to cancel)"
                : "Dictate your question"
      }
      aria-label="Dictate question"
      aria-pressed={recording}
      aria-busy={transcribing || phase === "starting"}
    >
      {recording ? (
        <span className="wave" aria-hidden="true">
          {BARS.map((m, i) => (
            <i key={i} style={{ height: 5 + Math.round(level * m * 15) }} />
          ))}
        </span>
      ) : transcribing || phase === "starting" ? (
        <Loader2 size={19} className="spin" />
      ) : (
        <Mic size={19} />
      )}
    </button>
  );
}
