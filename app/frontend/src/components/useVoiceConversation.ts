import { useEffect, useRef, useState } from "react";
import type { Reply } from "../types";

// Hands-free speech-to-speech conversation on top of the chat's own /ask call.
// Speech in:  POST /voice/stt (Sarvam -> Groq).  Speech out: /voice/speech (spoken rewrite) + /voice/tts.
// The person can interrupt: while the assistant speaks, the microphone is watched and speaking over it
// stops the voice at once and starts listening (barge-in).

export type VoiceState =
  | "off"
  | "listening"
  | "transcribing"
  | "thinking"
  | "speaking";

const MAX_RECORD_MS = 28000; // Sarvam REST limit is 30 s
const MIN_RECORD_MS = 400;
const MAX_VOICE_RMS = 0.02; // upper bound for the speech threshold
const MIN_VOICE_RMS = 0.006; // quiet microphones still count as speech above this
const MIN_VOICED_MS = 300; // total voiced time before it counts as speech: a click, breath or door is not a question
const SILENCE_MS = 1600; // a short thinking pause must not cut the sentence off
const NO_SPEECH_MS = 7000;
const MAX_BARGE_RMS = 0.05; // never need to be louder than this to interrupt
const MIN_BARGE_RMS = 0.012; // quiet microphones still interrupt above this
const BARGE_HITS = 3; // this many loud moments (50 ms each) ...
const BARGE_WINDOW_MS = 400; // ... within this window, so a single cough or click does not cut the answer off
const FOLLOWUP_WINDOW_MS = 60000; // "why?" counts as a follow-up for this long after an insurance answer
const PENDING_WINDOW_MS = 8000; // a half sentence waits this long for its second half
const BARGE_CALIBRATE_MS = 400; // first moments of the answer: measure the assistant's own echo
const PREROLL_MS = 1200;

type Adopted = {
  stream: MediaStream;
  recorder: MediaRecorder | null;
  chunks: Blob[];
};

const EXT: [string, string][] = [
  ["webm", "webm"],
  ["ogg", "ogg"],
  ["mp4", "mp4"],
  ["mpeg", "mp3"],
  ["wav", "wav"],
];
const extFor = (mime: string) =>
  EXT.find((e) => (mime || "").toLowerCase().includes(e[0]))?.[1] ?? "webm";
const langFor = (text: string) =>
  /[\u0900-\u097F]/.test(text) ? "hi-IN" : "en-IN";
// Float samples: the 8-bit byte version cannot see a quiet microphone (its steps are about 0.008).
const rms = (buf: Float32Array) => {
  let sum = 0;
  for (const v of buf) sum += v * v;
  return Math.sqrt(sum / buf.length);
};
const AudioCtx: typeof AudioContext | undefined =
  typeof window === "undefined"
    ? undefined
    : window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext;

export function voiceSupported() {
  return (
    typeof navigator !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia &&
    typeof MediaRecorder !== "undefined"
  );
}

export function useVoiceConversation(
  ask: (question: string) => Promise<Reply | undefined>,
  // Small talk is shown in the chat and spoken, but never sent to /ask.
  local: (question: string, answer: string) => void,
  resetKey: string,
  // True when an answer (typed or spoken) is already on screen: lets "explain the above response" through the gate.
  hasContext: () => boolean = () => false,
) {
  const hasContextRef = useRef(hasContext);
  hasContextRef.current = hasContext;
  const [state, setStateRaw] = useState<VoiceState>("off");
  const [note, setNote] = useState("");
  const [level, setLevel] = useState(0); // live microphone level 0..1, shown in the voice bar
  const askRef = useRef(ask);
  askRef.current = ask;
  const localRef = useRef(local);
  localRef.current = local;

  const m = useRef({
    active: false,
    token: 0,
    starting: false,
    stream: null as MediaStream | null,
    recorder: null as MediaRecorder | null,
    chunks: [] as Blob[],
    startedAt: 0,
    stopTimer: 0 as number,
    voiceHeard: null as boolean | null,
    audio: null as HTMLAudioElement | null,
    audioUrl: "",
    barge: null as { stop: () => void } | null,
    adopted: null as Adopted | null,
    lastAnswer: "",
    falseTriggers: 0,
    ackN: 0,
    userPeak: 0, // loudness of the person's last utterance, to size the interrupt threshold
    endAfterSpeech: false,
    afterQueryAt: 0, // when the last insurance question was answered: "why?" is a follow-up only for a short while
    pending: "", // an unfinished sentence ("tell me about the ..."), joined with the next words
    pendingAt: 0,
    ack: null as HTMLAudioElement | null,
    lastSpeech: "",
  }).current;

  const setState = (s: VoiceState) => setStateRaw(s);

  // ---- speaking ------------------------------------------------------------
  function stopBargeIn() {
    m.barge?.stop();
    m.barge = null;
  }
  function stopSpeaking() {
    stopBargeIn();
    if (m.ack) {
      m.ack.pause();
      m.ack = null;
    }
    if (m.audio) {
      m.audio.pause();
      m.audio = null;
    }
    if (m.audioUrl) {
      URL.revokeObjectURL(m.audioUrl);
      m.audioUrl = "";
    }
    if ("speechSynthesis" in window) speechSynthesis.cancel();
  }

  function startBargeIn() {
    if (m.barge || !m.active || !AudioCtx || !voiceSupported()) return;
    let cancelled = false;
    let cleanup = () => {
      cancelled = true;
    };
    m.barge = { stop: () => cleanup() };
    navigator.mediaDevices
      .getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      })
      .then((st) => {
        if (cancelled) {
          st.getTracks().forEach((t) => t.stop());
          return;
        }
        const ctx = new AudioCtx!();
        const an = ctx.createAnalyser();
        an.fftSize = 1024;
        ctx.createMediaStreamSource(st).connect(an);
        const buf = new Float32Array(an.fftSize);
        if (ctx.state === "suspended") void ctx.resume();
        const hits: number[] = [];
        const bargeStart = Date.now();
        let echo = 0; // how loud the assistant's own voice is in this microphone
        let mr: MediaRecorder | null = null;
        let pre: Blob[] = [];
        let roll = 0;
        // Keep the last ~1.2 s so the first words of an interruption are not lost.
        const startRoll = () => {
          if (cancelled) return;
          try {
            pre = [];
            const mine = pre;
            const rec = new MediaRecorder(st);
            mr = rec;
            rec.ondataavailable = (e) => {
              if (e.data && e.data.size) mine.push(e.data);
            };
            rec.start(100);
            roll = window.setTimeout(() => {
              const old = mr;
              mr = null;
              try {
                if (old) {
                  old.ondataavailable = null;
                  old.stop();
                }
              } catch {
                /* already stopped */
              }
              startRoll();
            }, PREROLL_MS);
          } catch {
            mr = null;
          }
        };
        startRoll();
        const iv = window.setInterval(() => {
          an.getFloatTimeDomainData(buf);
          const now = Date.now();
          const level = rms(buf);
          setLevel(Math.min(1, level / 0.1));
          if (now - bargeStart < BARGE_CALIBRATE_MS) {
            echo = Math.max(echo, level);
            return;
          }
          // Louder than the assistant's echo, but not louder than the person's own speech needs to be.
          let thr = Math.min(MAX_BARGE_RMS, Math.max(MIN_BARGE_RMS, echo * 2));
          if (m.userPeak > 0)
            thr = Math.min(thr, Math.max(MIN_BARGE_RMS, m.userPeak * 0.6));
          thr = Math.max(thr, echo * 1.3);
          // Natural speech dips between words: count loud moments in a short window, not one unbroken stretch.
          if (level > thr) hits.push(now);
          while (hits.length && now - hits[0] > BARGE_WINDOW_MS) hits.shift();
          {
            if (hits.length >= BARGE_HITS) {
              clearInterval(iv);
              clearTimeout(roll);
              ctx.close().catch(() => {});
              m.barge = null;
              cancelled = true;
              m.adopted = { stream: st, recorder: mr, chunks: pre };
              interrupt();
            }
          }
        }, 50);
        cleanup = () => {
          cancelled = true;
          clearInterval(iv);
          clearTimeout(roll);
          try {
            if (mr) {
              mr.ondataavailable = null;
              mr.stop();
            }
          } catch {
            /* already stopped */
          }
          ctx.close().catch(() => {});
          st.getTracks().forEach((t) => t.stop());
          m.barge = null;
        };
      })
      .catch(() => {
        m.barge = null;
      });
  }

  function interrupt() {
    m.token++; // anything still on its way (an old answer) is dropped
    stopSpeaking();
    setNote("Go ahead, I'm listening.");
    if (m.active) void listen();
  }

  async function spokenFor(question: string, reply: Reply) {
    const answer = reply.answer || "";
    if (!answer.trim()) return answer;
    try {
      const r = await fetch("/voice/speech", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, answer, lang: langFor(answer) }),
      });
      if (!r.ok) return answer;
      const j = await r.json();
      return (j.speech as string) || answer;
    } catch {
      return answer;
    }
  }

  async function classifyIntent(
    text: string,
    followUp: boolean,
  ): Promise<{
    kind: string;
    reply?: string;
    end?: boolean;
    noise?: boolean;
  }> {
    try {
      const r = await fetch("/voice/intent", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          after_query: followUp,
          has_context: hasContextRef.current(),
        }),
      });
      if (r.ok) return await r.json();
    } catch {
      /* the gate is unreachable: do nothing rather than guess a lookup */
    }
    return { kind: "silent" };
  }

  async function playAck(text: string) {
    try {
      const r = await fetch(`/voice/ack?lang=${langFor(text)}&n=${m.ackN++}`);
      if (r.status !== 200) return;
      const url = URL.createObjectURL(await r.blob());
      const a = new Audio(url);
      m.ack = a; // tracked so End or an interruption can silence it
      await new Promise<void>((res) => {
        a.addEventListener("ended", () => res());
        a.addEventListener("error", () => res());
        a.addEventListener("pause", () => res());
        a.play().catch(() => res());
      });
      if (m.ack === a) m.ack = null;
      URL.revokeObjectURL(url);
    } catch {
      /* silent: the answer still comes */
    }
  }

  async function browserSpeak(text: string, lang: string, my: number) {
    if (!("speechSynthesis" in window)) {
      setNote("Spoken reply unavailable. The answer is on screen.");
      listenAgain();
      return;
    }
    let speech = "";
    try {
      const r = await fetch("/voice/speakable", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, lang }),
      });
      if (r.ok) speech = ((await r.json()).speech as string) || "";
    } catch {
      /* stay silent rather than read unscrubbed text */
    }
    if (!speech || my !== m.token) return;
    const u = new SpeechSynthesisUtterance(speech);
    u.lang = lang;
    const voices = speechSynthesis.getVoices();
    const v =
      voices.find((x) => x.lang === lang) ||
      voices.find((x) => x.lang.startsWith(lang.slice(0, 2)));
    if (v) u.voice = v;
    u.onstart = () => {
      setState("speaking");
      startBargeIn();
    };
    u.onend = () => {
      stopBargeIn();
      listenAgain();
    };
    speechSynthesis.speak(u);
  }

  async function speak(text: string, reply: Reply, my: number) {
    if (text) m.lastSpeech = text;
    if (!text) {
      if (reply.refused) text = "I cannot help with that request.";
      else if (reply.value === "not_found")
        text = "I could not find this in LaneSure's data.";
    }
    if (!text) {
      listenAgain();
      return;
    }
    stopSpeaking();
    const lang = langFor(text);
    try {
      const r = await fetch("/voice/tts", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, lang }),
      });
      if (!r.ok) throw new Error("tts " + r.status);
      const blob = await r.blob();
      if (my !== m.token) return;
      m.audioUrl = URL.createObjectURL(blob);
      const a = new Audio(m.audioUrl);
      m.audio = a;
      a.onended = () => {
        stopBargeIn();
        listenAgain();
      };
      setState("speaking");
      setNote("");
      await a.play();
      startBargeIn();
    } catch {
      if (my === m.token) await browserSpeak(text, lang, my);
    }
  }

  // ---- listening -----------------------------------------------------------
  function releaseStream() {
    m.stream?.getTracks().forEach((t) => t.stop());
    m.stream = null;
  }

  // Stop recording by itself when the person pauses.
  function watchSilence(rec: MediaRecorder, st: MediaStream) {
    m.voiceHeard = null;
    if (!AudioCtx) return;
    let ctx: AudioContext;
    try {
      ctx = new AudioCtx();
    } catch {
      return;
    }
    m.voiceHeard = false;
    const an = ctx.createAnalyser();
    an.fftSize = 1024;
    ctx.createMediaStreamSource(st).connect(an);
    const buf = new Float32Array(an.fftSize);
    if (ctx.state === "suspended") void ctx.resume(); // a suspended context reads pure silence
    const t0 = Date.now();
    let lastVoice = t0;
    let peak = 0;
    let voicedTicks = 0;
    let floor = Infinity; // room noise: the quietest of the first half second
    let threshold = MAX_VOICE_RMS;
    const iv = window.setInterval(() => {
      if (rec.state !== "recording") {
        clearInterval(iv);
        setLevel(0);
        ctx.close().catch(() => {});
        return;
      }
      an.getFloatTimeDomainData(buf);
      const now = Date.now();
      const level = rms(buf);
      setLevel(Math.min(1, level / 0.1));
      if (now - t0 < 500) {
        floor = Math.min(floor, level);
        threshold = Math.min(
          MAX_VOICE_RMS,
          Math.max(MIN_VOICE_RMS, floor * 3),
        );
      }
      if (level > threshold) {
        voicedTicks++;
        if (voicedTicks * 100 >= MIN_VOICED_MS) m.voiceHeard = true;
        lastVoice = now;
        peak = Math.max(peak, level);
        m.userPeak = peak;
      }
      if (m.voiceHeard && now - lastVoice > SILENCE_MS) rec.stop();
      else if (!m.voiceHeard && now - t0 > NO_SPEECH_MS) rec.stop();
    }, 100);
  }

  function looksLikeEcho(text: string) {
    const w = (t: string) => t.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    const heard = w(text);
    const said = new Set(w(m.lastAnswer + " " + m.lastSpeech)); // the screen text and what was actually spoken
    return (
      heard.length >= 3 &&
      said.size > 0 &&
      heard.filter((x) => said.has(x)).length / heard.length >= 0.8
    );
  }

  // Noise or echo is not a question: keep listening (twice at most), then give up quietly.
  function resumeAfterFalseTrigger() {
    if (m.active && m.falseTriggers < 2) {
      m.falseTriggers++;
      setNote("");
      window.setTimeout(() => {
        if (m.active) void listen();
      }, 300);
      return true;
    }
    m.falseTriggers = 0;
    end("I heard nothing. Tap the voice button to try again, or type.");
    return false;
  }

  function listenAgain() {
    if (!m.active) return;
    if (m.endAfterSpeech) {
      m.endAfterSpeech = false;
      end();
      return;
    }
    if (m.recorder?.state === "recording") return;
    window.setTimeout(() => {
      if (m.active) void listen();
    }, 400);
  }

  async function listen() {
    if (m.starting || m.recorder?.state === "recording") return;
    if (!voiceSupported()) {
      end("This browser cannot record audio. Type your question instead.");
      return;
    }
    m.starting = true;
    stopSpeaking();
    try {
      const ad = m.adopted;
      m.adopted = null;
      const stream =
        ad?.stream ??
        (await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
        }));
      if (!m.active) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      m.stream = stream;
      const adoptedRec = ad?.recorder?.state === "recording" ? ad.recorder : null;
      const rec = adoptedRec ?? new MediaRecorder(stream);
      m.recorder = rec;
      m.chunks = adoptedRec && ad ? ad.chunks : [];
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size) m.chunks.push(e.data);
      };
      rec.onstop = () => {
        clearTimeout(m.stopTimer);
        releaseStream();
        const dur = Date.now() - m.startedAt;
        const blob = new Blob(m.chunks, { type: rec.mimeType || "audio/webm" });
        m.recorder = null;
        if (!m.active) return;
        if (dur < MIN_RECORD_MS || !blob.size || m.voiceHeard === false) {
          resumeAfterFalseTrigger();
          return;
        }
        void transcribe(blob, extFor(rec.mimeType));
      };
      m.startedAt = Date.now();
      if (rec.state !== "recording") rec.start();
      watchSilence(rec, stream);
      setState("listening");
      setNote("");
      m.stopTimer = window.setTimeout(() => {
        if (rec.state === "recording") rec.stop();
      }, MAX_RECORD_MS);
    } catch (e) {
      releaseStream();
      m.recorder = null;
      const n = (e as { name?: string })?.name;
      end(
        n === "NotAllowedError"
          ? "Microphone permission was denied. Type your question instead."
          : n === "NotFoundError"
            ? "No microphone found. Type your question instead."
            : "Microphone unavailable. Type your question instead.",
      );
    } finally {
      m.starting = false;
    }
  }

  async function transcribe(blob: Blob, ext: string) {
    const my = ++m.token;
    setState("transcribing");
    const form = new FormData();
    form.append("audio", blob, "speech." + ext);
    form.append("language", ""); // auto-detect: Sarvam codemix handles Hindi-English mixing
    let text = "";
    try {
      const r = await fetch("/voice/stt", { method: "POST", body: form });
      if (!r.ok) throw new Error(String(r.status));
      text = ((await r.json()).text as string) || "";
    } catch {
      if (my === m.token)
        end("Speech recognition failed. You can type your question instead.");
      return;
    }
    if (my !== m.token || !m.active) return;
    if (!text.trim() || looksLikeEcho(text)) {
      resumeAfterFalseTrigger();
      return;
    }
    m.falseTriggers = 0;
    setState("thinking");
    // Guardrail: only insurance questions reach /ask. Join an unfinished sentence with these words first.
    const joined = !!m.pending && Date.now() - m.pendingAt < PENDING_WINDOW_MS;
    const heard = joined ? `${m.pending} ${text}` : text;
    m.pending = "";
    // joined sentences get no follow-up leniency: only a clear insurance word can send them to /ask
    const followUp = !joined && Date.now() - m.afterQueryAt < FOLLOWUP_WINDOW_MS;
    const intent = await classifyIntent(heard, followUp);
    if (my !== m.token || !m.active) return;
    if (intent.kind === "incomplete") {
      // "and the" from silence is noise: drop it. A real half sentence waits for the rest.
      if (!intent.noise) {
        m.pending = heard;
        m.pendingAt = Date.now();
      }
      m.falseTriggers = 0;
      listenAgain();
      return;
    }
    if (intent.kind === "silent") {
      listenAgain(); // "okay", "hmm", "stop it": nothing to say, nothing to look up
      return;
    }
    if (intent.kind === "repeat" && m.lastSpeech) {
      await speak(
        m.lastSpeech,
        { answer: m.lastSpeech, value: null, sources: [], refused: false, mode: "voice-repeat", evidence: [] },
        my,
      );
      return;
    }
    if (
      (intent.kind === "smalltalk" ||
        intent.kind === "offtopic" ||
        intent.kind === "repeat") &&
      intent.reply
    ) {
      m.lastAnswer = intent.reply;
      m.afterQueryAt = 0; // small talk or off-topic ends the insurance thread
      m.endAfterSpeech = !!intent.end;
      localRef.current(heard, intent.reply);
      await speak(
        intent.reply,
        {
          answer: intent.reply,
          value: null,
          sources: [],
          refused: false,
          mode: "voice-smalltalk",
          evidence: [],
        },
        my,
      );
      return;
    }
    const ack = playAck(heard);
    const reply = await askRef.current(heard);
    if (my !== m.token || !m.active) return;
    if (!reply) {
      end("The assistant did not answer. See the message on screen.");
      return;
    }
    m.lastAnswer = reply.answer || "";
    m.afterQueryAt = Date.now(); // only an answered question opens a follow-up window
    await ack;
    if (my !== m.token || !m.active) return;
    const speech = await spokenFor(text, reply);
    if (my !== m.token || !m.active) return;
    await speak(speech, reply, my);
  }

  // ---- public controls -----------------------------------------------------
  function end(message = "") {
    m.active = false;
    m.pending = "";
    m.token++;
    clearTimeout(m.stopTimer);
    stopSpeaking();
    if (m.recorder) {
      m.recorder.onstop = null;
      try {
        if (m.recorder.state === "recording") m.recorder.stop();
      } catch {
        /* already stopped */
      }
      m.recorder = null;
    }
    releaseStream();
    if (m.adopted) {
      m.adopted.stream.getTracks().forEach((t) => t.stop());
      m.adopted = null;
    }
    setState("off");
    setNote(message);
  }

  function start() {
    if (m.active) return;
    m.active = true;
    m.afterQueryAt = 0;
    m.pending = "";
    m.falseTriggers = 0;
    m.lastAnswer = "";
    setNote("");
    void listen();
  }

  function toggle() {
    if (m.active) end();
    else start();
  }

  useEffect(() => {
    end();
    // a new identity must never hear the previous role's answer
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetKey]);
  useEffect(() => () => end(), []); // eslint-disable-line react-hooks/exhaustive-deps

  return { state, note, level, toggle, stop: () => end() };
}
