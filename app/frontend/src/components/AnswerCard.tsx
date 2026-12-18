import { useEffect, useState } from "react";
import {
  ShieldCheck,
  Volume2,
  Square,
  FileText,
  ChevronRight,
} from "lucide-react";
import type { Reply } from "../types";

export function AnswerCard({ reply }: { reply: Reply }) {
  const [tab, setTab] = useState<"answer" | "sources">("answer");
  const [speaking, setSpeaking] = useState(false);
  const [speechError, setSpeechError] = useState("");

  useEffect(
    () => () => {
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    },
    [],
  );

  function speak() {
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    const utterance = new SpeechSynthesisUtterance(reply.answer);
    utterance.lang = "en-IN";
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => {
      setSpeaking(false);
      setSpeechError(
        "Audio playback is unavailable in this browser. Read the text answer below.",
      );
    };
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    setSpeaking(true);
  }

  const modeLabel = reply.refused
    ? "Access boundary"
    : reply.mode === "calculator"
      ? "Claim calculation"
      : reply.mode === "rag"
        ? "AI synthesis"
        : reply.mode === "database"
          ? "Claim record"
          : "Source excerpts";

  return (
    <article className="answer-card">
      <div className="answer-heading">
        <span className="mini-logo" aria-hidden="true">
          <ShieldCheck size={17} />
        </span>
        <strong>LaneSure assistant</strong>
        <span className={reply.refused ? "badge failed" : "badge ready"}>
          {modeLabel}
        </span>
        <button
          className="icon-button"
          aria-label={speaking ? "Stop reading" : "Read answer aloud"}
          onClick={speak}
          disabled={!("speechSynthesis" in window)}
        >
          {speaking ? <Square size={16} /> : <Volume2 size={17} />}
        </button>
      </div>

      <div className="tabs" role="tablist" aria-label="Answer details">
        <button
          role="tab"
          aria-selected={tab === "answer"}
          onClick={() => setTab("answer")}
        >
          Response
        </button>
        <button
          role="tab"
          aria-selected={tab === "sources"}
          onClick={() => setTab("sources")}
        >
          Sources <span>{reply.sources.length}</span>
        </button>
      </div>

      {speechError && <p className="notice">{speechError}</p>}

      {tab === "answer" ? (
        <div className="answer-body">
          <p>{reply.answer}</p>
          {reply.value !== null && reply.value !== "not_found" && (
            <div className="result-value">
              <small>Returned value</small>
              <strong>{String(reply.value)}</strong>
            </div>
          )}
          {reply.evidence.map((e, i) => (
            <details key={i} open={i === 0}>
              <summary>
                <FileText size={15} />
                <span className="evidence-source">{e.source}</span>
                <span className="evidence-locator">{e.locator}</span>
                <ChevronRight size={15} />
              </summary>
              <blockquote>{e.text}</blockquote>
            </details>
          ))}
        </div>
      ) : (
        <div className="answer-body">
          {reply.sources.length ? (
            reply.sources.map((s, i) => (
              <p className="source-row" key={i}>
                <FileText size={16} />
                <span>{s}</span>
              </p>
            ))
          ) : (
            <p>No sources were cited for this response.</p>
          )}
        </div>
      )}
    </article>
  );
}
