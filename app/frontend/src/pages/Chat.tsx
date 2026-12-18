import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  ShieldCheck,
  Plus,
  FileText,
  Search,
  CheckCircle2,
} from "lucide-react";
import { api } from "../api";
import type { Identity, Reply } from "../types";
import { VoiceButton } from "../components/VoiceButton";
import { AnswerCard } from "../components/AnswerCard";
type Turn = { question: string; reply?: Reply; error?: string };
export function Chat({ user }: { user: Identity }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const conversation = useRef(crypto.randomUUID());
  const bottom = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns, busy]);
  async function send(text = question) {
    if (!text.trim() || busy) return;
    setError("");
    setBusy(true);
    setQuestion("");
    setTurns((t) => [...t, { question: text }]);
    abort.current = new AbortController();
    const timeout = setTimeout(() => abort.current?.abort(), 55000);
    try {
      const reply = await api<Reply>("/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: text,
          user: { id: user.id, role: user.role },
          conversation_id: conversation.current,
        }),
        signal: abort.current.signal,
      });
      setTurns((t) =>
        t.map((turn, i) => (i === t.length - 1 ? { ...turn, reply } : turn)),
      );
    } catch (e) {
      const message =
        e instanceof Error && e.name === "AbortError"
          ? "The request timed out. You can retry."
          : e instanceof Error
            ? e.message
            : "Could not reach the assistant.";
      setTurns((t) =>
        t.map((turn, i) =>
          i === t.length - 1 ? { ...turn, error: message } : turn,
        ),
      );
    } finally {
      clearTimeout(timeout);
      setBusy(false);
    }
  }
  const docs = import.meta.env.DEV ? "/documents.html" : "/documents";
  return (
    <div className="chat-page">
      <div className="page-top">
        <div>
          <span className="eyebrow">YOUR CLAIMS COMPANION</span>
          <h1>A little clarity goes a long way.</h1>
          <p>
            Ask a question. Explore the evidence. Understand your next step.
          </p>
        </div>
        <button
          className="secondary"
          disabled={busy}
          onClick={() => {
            setTurns([]);
            conversation.current = crypto.randomUUID();
          }}
        >
          <Plus size={16} />
          New conversation
        </button>
      </div>
      <div className="chat-columns">
        <section className="chat-main">
          {!turns.length ? (
            <div className="welcome">
              <div className="welcome-symbol">
                <ShieldCheck size={34} />
              </div>
              <span className="eyebrow">LET’S MAKE IT CLEAR</span>
              <h2>What can we help you understand?</h2>
              <p>
                Check a claim or explore your documents.
                <br />
                Every useful answer starts with the right evidence.
              </p>
              <div className="suggestions">
                <button
                  onClick={() =>
                    send("What is the status of my claim CL-26-0001184?")
                  }
                >
                  <CheckCircle2 size={19} />
                  <span>
                    Check my claim status<small>Look up a claim record</small>
                  </span>
                  <ArrowUpRight size={17} />
                </button>
                <button
                  onClick={() =>
                    setQuestion("What does my document say about depreciation?")
                  }
                >
                  <Search size={19} />
                  <span>
                    Understand a policy
                    <small>Search your uploaded documents</small>
                  </span>
                  <ArrowUpRight size={17} />
                </button>
              </div>
            </div>
          ) : (
            <div className="conversation" aria-live="polite">
              {turns.map((turn, i) => (
                <div className="turn" key={i}>
                  <div className="question-bubble">{turn.question}</div>
                  {turn.reply && <AnswerCard reply={turn.reply} />}{" "}
                  {turn.error && (
                    <div className="notice error" role="alert">
                      {turn.error}
                      <button
                        disabled={busy}
                        onClick={() => send(turn.question)}
                      >
                        Retry question
                      </button>
                    </div>
                  )}
                </div>
              ))}
              {busy && (
                <div className="thinking">
                  <span className="spinner" />
                  Checking available evidence…
                </div>
              )}
              <div ref={bottom} />
            </div>
          )}
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              void send();
            }}
          >
            <label className="sr-only" htmlFor="question">
              Ask a claims question
            </label>
            <textarea
              id="question"
              maxLength={4000}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about a claim or your uploaded documents…"
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
            />
            <div className="composer-bottom">
              <a href={docs}>
                <Plus size={17} />
                Add documents
              </a>
              <span>Shift + Enter for a new line</span>
              <VoiceButton
                disabled={busy}
                onText={setQuestion}
                onError={setError}
              />
              <button
                className="send-button"
                type="submit"
                disabled={busy || !question.trim()}
                aria-label="Send question"
              >
                <ArrowUp size={19} />
              </button>
            </div>
          </form>
          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          <p className="composer-note">
            Check source passages before relying on an answer. The assistant
            cannot approve claims.
          </p>
        </section>
        <aside className="context-panel">
          <span className="eyebrow">IN THIS WORKSPACE</span>
          <h3>Evidence comes first.</h3>
          <div className="context-item">
            <span>01</span>
            <div>
              <strong>Bring your documents</strong>
              <p>Policies, letters, spreadsheets and scanned images.</p>
            </div>
          </div>
          <div className="context-item">
            <span>02</span>
            <div>
              <strong>Ask in your own words</strong>
              <p>Type a question or use the microphone.</p>
            </div>
          </div>
          <div className="context-item">
            <span>03</span>
            <div>
              <strong>See the source</strong>
              <p>Inspect the passage behind each response.</p>
            </div>
          </div>
          <a className="document-link" href={docs}>
            <FileText size={18} />
            Open document library
            <ArrowUpRight size={16} />
          </a>
          <div className="demo-note">
            DEMO WORKSPACE
            <p>
              Uses synthetic insurance data. The identity selector is for
              testing, not secure sign-in.
            </p>
          </div>
        </aside>
      </div>
    </div>
  );
}
