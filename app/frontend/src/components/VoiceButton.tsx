import { useEffect, useRef, useState } from "react";
import { Mic, Square } from "lucide-react";
type Recognition = {
  lang: string;
  interimResults: boolean;
  onresult:
    | ((e: {
        results: { [key: number]: { [key: number]: { transcript: string } } };
      }) => void)
    | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};
type VoiceWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};
export function VoiceButton({
  onText,
  onError,
  disabled,
}: {
  onText: (s: string) => void;
  onError: (s: string) => void;
  disabled: boolean;
}) {
  const [listening, setListening] = useState(false);
  const ref = useRef<Recognition | null>(null);
  const w = window as VoiceWindow;
  const supported = !!(w.SpeechRecognition || w.webkitSpeechRecognition);
  useEffect(
    () => () => {
      if (ref.current) {
        ref.current.onend = null;
        ref.current.onresult = null;
        ref.current.onerror = null;
        ref.current.abort();
      }
    },
    [],
  );
  function toggle() {
    if (listening) {
      ref.current?.stop();
      return;
    }
    const Constructor = w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!Constructor) return;
    const recognition = new Constructor();
    ref.current = recognition;
    recognition.lang = "en-IN";
    recognition.interimResults = false;
    recognition.onresult = (e) => onText(e.results[0][0].transcript);
    recognition.onerror = (e) => {
      setListening(false);
      onError(
        e.error === "not-allowed"
          ? "Microphone access was denied. Enable it in browser settings or type your question."
          : "Speech recognition could not finish. Please try again or type your question.",
      );
    };
    recognition.onend = () => setListening(false);
    try {
      recognition.start();
      setListening(true);
    } catch {
      onError("Microphone is busy. Please try again.");
    }
  }
  return (
    <button
      type="button"
      className={"icon-button " + (listening ? "recording" : "")}
      disabled={disabled || !supported}
      onClick={toggle}
      title={
        supported
          ? "Dictate your question"
          : "Voice input is not supported in this browser. Try Chrome."
      }
      aria-label={listening ? "Stop recording" : "Dictate question"}
    >
      {listening ? <Square size={18} /> : <Mic size={19} />}
    </button>
  );
}
