import { useEffect, useState } from "react";
import {
  ShieldCheck,
  Volume2,
  Square,
  FileText,
  ChevronRight,
  ThumbsUp,
  ThumbsDown,
  Check,
} from "lucide-react";
import { api } from "../api";
import type { Identity, Reply } from "../types";

export function AnswerCard({
  reply,
  question,
  user,
}: {
  reply: Reply;
  question?: string;
  user?: Identity;
}) {
  const [tab, setTab] = useState<"answer" | "sources">("answer");
  const [speaking, setSpeaking] = useState(false);
  const [speechError, setSpeechError] = useState("");
  const [fbState, setFbState] = useState<"idle" | "flagging" | "sent_up" | "sent_down">("idle");
  const [failureTag, setFailureTag] = useState("missing_synonym");
  const [expectedValue, setExpectedValue] = useState("");
  const [expectedSource, setExpectedSource] = useState("");
  const [managerNote, setManagerNote] = useState("");
  const [fbBusy, setFbBusy] = useState(false);

  async function sendFeedback(rating: "up" | "down") {
    if (!question || !user || fbBusy) return;
    setFbBusy(true);
    try {
      await api("/api/feedback", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-User-ID": user.id,
          "X-User-Role": user.role,
        },
        body: JSON.stringify({
          rating,
          question,
          trace_id: reply.trace_id || null,
          failure_tag: rating === "up" ? "verified_good" : failureTag,
          original_value: reply.value,
          expected_value: rating === "down" && expectedValue.trim() ? expectedValue.trim() : null,
          expected_source: rating === "down" && expectedSource.trim() ? expectedSource.trim() : null,
          manager_note: rating === "down" ? managerNote.trim() : "",
        }),
      });
      setFbState(rating === "up" ? "sent_up" : "sent_down");
    } catch {
      /* ignore transient telemetry error */
    } finally {
      setFbBusy(false);
    }
  }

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

      {question && user && (
        <div className="feedback-bar">
          {fbState === "sent_up" ? (
            <span className="feedback-ack">
              <Check size={14} /> Logged positive signal to Workbench
            </span>
          ) : fbState === "sent_down" ? (
            <span className="feedback-ack">
              <Check size={14} /> Queued in Outer-Loop Workbench for Eval-Gated improvement
            </span>
          ) : (
            <>
              <div className="feedback-actions">
                <small className="trace-pill">
                  {reply.trace_id ? `Trace ${reply.trace_id}` : "Harness active"}
                </small>
                <button
                  type="button"
                  className="fb-btn"
                  title="Mark response accurate"
                  disabled={fbBusy}
                  onClick={() => void sendFeedback("up")}
                >
                  <ThumbsUp size={14} />
                </button>
                <button
                  type="button"
                  className={"fb-btn " + (fbState === "flagging" ? "active" : "")}
                  title="Flag or correct for Outer-Loop Workbench"
                  disabled={fbBusy}
                  onClick={() =>
                    setFbState((s) => (s === "flagging" ? "idle" : "flagging"))
                  }
                >
                  <ThumbsDown size={14} />
                </button>
              </div>
              {fbState === "flagging" && (
                <div className="feedback-form">
                  <div className="feedback-row">
                    <select
                      value={failureTag}
                      onChange={(e) => setFailureTag(e.target.value)}
                      aria-label="Failure category"
                    >
                      <option value="missing_synonym">Missing Hinglish / Synonym</option>
                      <option value="retrieval_miss">Wrong Clause / Document</option>
                      <option value="value_drift">Value / Calculation Formatting</option>
                      <option value="should_refuse">Should Have Refused</option>
                    </select>
                    <input
                      type="text"
                      placeholder="Expected value (e.g. 2500 or 48 hours)"
                      value={expectedValue}
                      onChange={(e) => setExpectedValue(e.target.value)}
                    />
                    <input
                      type="text"
                      placeholder="Expected source (e.g. 16_Motor_Claims_Manual_2026.pdf, section 7.3)"
                      value={expectedSource}
                      onChange={(e) => setExpectedSource(e.target.value)}
                    />
                  </div>
                  <div className="feedback-row">
                    <input
                      type="text"
                      placeholder="Correction note or procedural rule hint for Workbench..."
                      value={managerNote}
                      onChange={(e) => setManagerNote(e.target.value)}
                    />
                    <button
                      type="button"
                      className="fb-submit"
                      disabled={fbBusy}
                      onClick={() => void sendFeedback("down")}
                    >
                      Send to Workbench
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </article>
  );
}
