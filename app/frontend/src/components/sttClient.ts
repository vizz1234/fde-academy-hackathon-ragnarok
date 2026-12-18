// Small client for POST /voice/stt, used by the dictate (mic icon) button.
// The voice-conversation hook has its own copy of this logic and is intentionally left untouched.

export class SttError extends Error {
  status: number;
  constructor(status: number) {
    super("stt " + status);
    this.status = status;
  }
}

const EXT: [string, string][] = [
  ["webm", "webm"],
  ["ogg", "ogg"],
  ["mp4", "mp4"],
  ["aac", "mp4"],
  ["mpeg", "mp3"],
  ["wav", "wav"],
];

export const extFor = (mime: string) =>
  EXT.find((e) => (mime || "").toLowerCase().includes(e[0]))?.[1] ?? "webm";

/** Send one recording; resolves with the transcript (empty string when no speech was found). */
export async function transcribeBlob(
  blob: Blob,
  mime: string,
  signal?: AbortSignal,
): Promise<string> {
  const form = new FormData();
  form.append("audio", blob, "speech." + extFor(mime));
  form.append("language", ""); // auto-detect: Sarvam codemix handles Hindi-English mixing
  const r = await fetch("/voice/stt", { method: "POST", body: form, signal });
  if (!r.ok) throw new SttError(r.status);
  const data = await r.json();
  return typeof data?.text === "string" ? data.text : "";
}

/** Plain-language message for a failed /voice/stt call. Never shows a raw status or response body. */
export function sttMessage(err: unknown): string {
  if (typeof navigator !== "undefined" && navigator.onLine === false)
    return "You appear to be offline. Type your question instead.";
  if (err instanceof SttError) {
    if (err.status === 429)
      return "Too many voice requests. Wait a moment and try again.";
    if (err.status === 503)
      return "Speech recognition is unavailable right now. Type your question instead.";
    if (err.status === 413)
      return "That recording was too long. Keep it under 25 seconds.";
    if (err.status === 400 || err.status === 415)
      return "Could not read that recording. Please try again.";
  }
  return "Speech recognition failed. Type your question instead.";
}

/** Plain-language message for a getUserMedia failure. */
export function micMessage(err: unknown): string {
  const name = (err as { name?: string } | null)?.name;
  if (name === "NotAllowedError" || name === "SecurityError")
    return "Microphone access was denied. Allow it in the browser's site settings or type your question.";
  if (name === "NotFoundError" || name === "OverconstrainedError")
    return "No microphone found. Connect one or type your question.";
  if (name === "NotReadableError" || name === "AbortError")
    return "The microphone is in use by another app. Close it and try again.";
  return "Microphone unavailable. Type your question instead.";
}
