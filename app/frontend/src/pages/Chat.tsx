import { useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  FileText,
  Shield,
  Paperclip,
  AudioLines,
  X,
} from "lucide-react";
import { api, isTransient } from "../api";
import {
  isBackReference,
  normaliseClaimIds,
  withEarlierAnswer,
} from "../components/followUp";
import type { DocumentRecord, Identity, Reply } from "../types";
import { VoiceButton } from "../components/VoiceButton";
import { AnswerCard } from "../components/AnswerCard";
import {
  useVoiceConversation,
  voiceSupported,
} from "../components/useVoiceConversation";

type Attachment = {
  localId: string;
  id?: string;
  name: string;
  status: "uploading" | "ready" | "failed";
  error?: string;
};

type Turn = {
  question: string;
  attachments?: string[];
  reply?: Reply;
  localAnswer?: string; // spoken small talk, not from /ask
  error?: string;
};

const ROLE_SCOPE: Record<Identity["role"], string> = {
  customer: "Own claims and policies, plus public policy wordings.",
  claims_executive:
    "All claims with phone, email, and registration masked; staff manuals.",
  claims_manager:
    "Full claims access, unmasked contacts, and restricted SIU case files.",
};

export function Chat({ user }: { user: Identity }) {
  const [question, setQuestion] = useState("");
  // Dictation: the box text before the phrase being spoken, so live drafts can replace each other.
  const questionRef = useRef(question);
  questionRef.current = question;
  const phraseBase = useRef<string | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const conversation = useRef<string>(crypto.randomUUID());
  const bottom = useRef<HTMLDivElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => () => abort.current?.abort(), []);

  // Resume this identity's conversation after a reload or a later visit: the id is remembered per identity
  // and the saved questions/answers come back from the server, which only returns the caller's own turns.
  useEffect(() => {
    setTurns([]);
    setAttachments([]);
    setError("");
    const key = "lanesure-conv:" + user.id;
    const stored = localStorage.getItem(key);
    conversation.current = stored || crypto.randomUUID();
    let cancelled = false;
    type Saved = {
      conversation_id: string | null;
      turns: { question: string; answer: string }[];
    };
    const path = stored
      ? "/api/conversations/" + encodeURIComponent(stored)
      : "/api/conversations/latest";
    api<Saved>(path, { headers: { "X-User-ID": user.id } })
      .then((saved) => {
        if (cancelled) return;
        if (!stored && saved.conversation_id) {
          conversation.current = saved.conversation_id;
        }
        localStorage.setItem(key, conversation.current);
        setTurns((current) =>
          current.length
            ? current
            : saved.turns.map((t) => ({
                question: t.question,
                reply: {
                  answer: t.answer,
                  value: null,
                  sources: [],
                  refused: false,
                  mode: "restored",
                  evidence: [],
                },
              })),
        );
      })
      .catch(() => {
        if (!cancelled) localStorage.setItem(key, conversation.current);
      });
    return () => {
      cancelled = true;
    };
  }, [user.id]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns, busy]);

  async function attachFile(file?: File) {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      setError("Choose a file smaller than 10 MB.");
      return;
    }
    setError("");
    const localId = crypto.randomUUID();
    setAttachments((list) => [
      ...list,
      { localId, name: file.name, status: "uploading" },
    ]);
    try {
      const form = new FormData();
      form.append("file", file);
      const doc = await api<DocumentRecord>("/api/documents", {
        method: "POST",
        headers: { "X-User-ID": user.id },
        body: form,
      });
      setAttachments((list) =>
        list.map((item) =>
          item.localId === localId
            ? {
                ...item,
                id: doc.id,
                status: doc.status === "ready" ? "ready" : "failed",
                error: doc.status === "ready" ? undefined : doc.message,
              }
            : item,
        ),
      );
      if (doc.status !== "ready") {
        setError(doc.message);
      }
    } catch (e) {
      const message =
        e instanceof Error ? e.message : "Could not upload attachment.";
      setAttachments((list) =>
        list.map((item) =>
          item.localId === localId
            ? { ...item, status: "failed", error: message }
            : item,
        ),
      );
      setError(message);
    } finally {
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  function removeAttachment(localId: string) {
    const removed = attachments.find((item) => item.localId === localId);
    setAttachments((list) => list.filter((item) => item.localId !== localId));
    // An unsent attachment the user took back must not stay searchable.
    if (removed?.id) {
      api("/api/documents/" + removed.id, {
        method: "DELETE",
        headers: { "X-User-ID": user.id },
      }).catch(() => setError("Could not remove the file from your documents."));
    }
  }

  async function send(text = question): Promise<Reply | undefined> {
    const readyAttachments = attachments.filter(
      (item) => item.status === "ready" && item.id,
    );
    const hasUploading = attachments.some((item) => item.status === "uploading");
    if (!text.trim() || busy || hasUploading) return undefined;
    // "claim 260003896" -> "claim CL-26-0003896", so the question names a real claim (shown as understood).
    text = normaliseClaimIds(text);

    setError("");
    setBusy(true);
    setQuestion("");
    setAttachments([]);
    setTurns((t) => [
      ...t,
      {
        question: text,
        attachments: readyAttachments.map((a) => a.name),
      },
    ]);
    abort.current = new AbortController();
    const timeout = setTimeout(() => abort.current?.abort(), 55000);
    // "Explain the above response": /ask sees one question at a time, so carry the earlier question and answer.
    const earlier = [...turns].reverse().find((t) => t.reply && t.reply.answer);
    const sentQuestion =
      earlier?.reply && isBackReference(text)
        ? withEarlierAnswer(text, earlier.question, earlier.reply.answer)
        : text;
    const body = JSON.stringify({
      question: sentQuestion,
      user: { id: user.id, role: user.role },
      conversation_id: conversation.current,
      document_ids: readyAttachments
        .map((a) => a.id)
        .filter((id): id is string => Boolean(id)),
    });
    try {
      let reply: Reply | undefined;
      // The platform answers 429/502/503/504 while an instance starts or a new version rolls out; /ask only reads,
      // so repeating it is safe. Two quiet retries, then show the message.
      for (let attempt = 0; ; attempt++) {
        try {
          reply = await api<Reply>("/ask", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body,
            signal: abort.current.signal,
          });
          break;
        } catch (err) {
          if (!isTransient(err) || attempt >= 2) throw err;
          await new Promise((r) => setTimeout(r, 3000 * (attempt + 1)));
          if (abort.current?.signal.aborted) throw err;
        }
      }
      setTurns((t) =>
        t.map((turn, i) => (i === t.length - 1 ? { ...turn, reply } : turn)),
      );
      return reply;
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
      return undefined;
    } finally {
      clearTimeout(timeout);
      setBusy(false);
    }
  }

  // Hands-free voice conversation: the transcript goes through the same send() as typed questions.
  const voice = useVoiceConversation(
    (text) => send(text),
    (text, answer) =>
      setTurns((t) => [...t, { question: text, localAnswer: answer }]),
    user.id,
    () => turns.some((t) => t.reply && t.reply.answer),
  );
  const talking = voice.state !== "off";
  const [dictating, setDictating] = useState(false); // the mic icon is recording or transcribing
  const VOICE_LABEL: Record<string, string> = {
    listening: "Listening… just speak, I'll answer when you pause.",
    transcribing: "Transcribing…",
    thinking: "Checking claims records…",
    speaking: "Speaking… talk over me to interrupt.",
  };

  const docs = import.meta.env.DEV ? "/documents.html" : "/documents";
  const latestReply = [...turns].reverse().find((t) => t.reply)?.reply;
  const uploadingAttachment = attachments.some(
    (item) => item.status === "uploading",
  );

  return (
    <div className="chat-page">
      <div className="page-top">
        <div>
          <h1>Claims assistant</h1>
          <p>
            Calculate claim payables, verify claim status, or attach a file to
            ask about it right here.
          </p>
        </div>
        <button
          className="secondary"
          disabled={busy}
          onClick={() => {
            setTurns([]);
            setAttachments([]);
            conversation.current = crypto.randomUUID();
            localStorage.setItem("lanesure-conv:" + user.id, conversation.current);
          }}
        >
          <span>New conversation</span>
        </button>
      </div>

      <div className="chat-columns">
        <section className="chat-main">
          {!turns.length ? (
            <div className="welcome">
              <h2>Start with a claim, policy question, or attachment</h2>
              <p>
                Answers cite exact database tables or document passages, and
                respect the active identity’s access boundary.
              </p>
            </div>
          ) : (
            <div className="conversation" aria-live="polite">
              {turns.map((turn, i) => (
                <div className="turn" key={i}>
                  <div className="question-bubble">
                    {turn.attachments && turn.attachments.length > 0 && (
                      <div className="question-attachments">
                        {turn.attachments.map((name, idx) => (
                          <span key={idx}>
                            <Paperclip size={13} />
                            {name}
                          </span>
                        ))}
                      </div>
                    )}
                    <div>{turn.question}</div>
                  </div>
                  {turn.reply && (
                    <AnswerCard
                      reply={turn.reply}
                      question={turn.question}
                      user={user}
                    />
                  )}
                  {turn.localAnswer && (
                    <div className="local-answer">{turn.localAnswer}</div>
                  )}
                  {turn.error && (
                    <div className="notice error" role="alert">
                      {turn.error}
                      <button
                        disabled={busy}
                        onClick={() => void send(turn.question)}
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
                  Checking claims records and documents…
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
            {attachments.length > 0 && (
              <div className="attachment-bar" aria-label="Attached files">
                {attachments.map((item) => (
                  <span
                    key={item.localId}
                    className={`attachment-chip ${item.status}`}
                  >
                    <Paperclip size={13} />
                    <span className="attachment-name">{item.name}</span>
                    {item.status === "uploading" && (
                      <span className="attachment-state">Uploading…</span>
                    )}
                    {item.status === "failed" && (
                      <span className="attachment-state">Failed</span>
                    )}
                    <button
                      type="button"
                      aria-label={`Remove ${item.name}`}
                      onClick={() => removeAttachment(item.localId)}
                    >
                      <X size={13} />
                    </button>
                  </span>
                ))}
              </div>
            )}

            <label className="sr-only" htmlFor="question">
              Ask a claims question
            </label>
            <textarea
              id="question"
              maxLength={4000}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about a claim number (e.g. CL-26-0004802), policy rule, or attached file…"
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
            />
            {talking && (
              <div className="voice-bar" role="status" aria-live="polite">
                <span className={"voice-dot " + voice.state} />
                <span>{VOICE_LABEL[voice.state]}</span>
                {(voice.state === "listening" || voice.state === "speaking") && (
                  <span
                    className="voice-meter"
                    title="Microphone level: it should move when you speak"
                  >
                    <span style={{ width: `${Math.round(voice.level * 100)}%` }} />
                  </span>
                )}
                <button type="button" onClick={voice.stop}>
                  End conversation
                </button>
              </div>
            )}
            <div className="composer-bottom">
              <button
                type="button"
                className="attach-button"
                disabled={busy}
                aria-label="Attach document or audio"
                title="Attach file to reference in chat"
                onClick={() => fileInput.current?.click()}
              >
                <Paperclip size={17} />
                <span>Attach file</span>
              </button>
              <input
                ref={fileInput}
                type="file"
                className="sr-only"
                accept=".pdf,.png,.jpg,.jpeg,.webp,.docx,.xlsx,.csv,.txt,.md,.wav"
                onChange={(e) => void attachFile(e.target.files?.[0])}
              />
              <span className="shortcut-hint">
                Enter to send · Shift+Enter for new line
              </span>
              <VoiceButton
                disabled={busy || talking}
                resetKey={user.id}
                onBusyChange={(b) => {
                  if (b) phraseBase.current = null; // a new dictation starts from the box as it is now
                  setDictating(b);
                }}
                onText={(t, final) => {
                  // A live draft replaces the previous draft of the same phrase; a final closes the phrase.
                  if (phraseBase.current === null) phraseBase.current = questionRef.current;
                  const base = phraseBase.current;
                  if (t) setQuestion(base.trim() ? base.trimEnd() + " " + t : t);
                  if (final) phraseBase.current = null;
                }}
                onError={setError}
              />
              <button
                type="button"
                className={"icon-button " + (talking ? "recording" : "")}
                disabled={
                  !voiceSupported() || dictating || (busy && !talking)
                }
                onClick={voice.toggle}
                title={
                  voiceSupported()
                    ? "Talk with the assistant (hands-free, you can interrupt)"
                    : "Voice conversation needs a browser with microphone access. Try Chrome."
                }
                aria-label={
                  talking ? "End voice conversation" : "Start voice conversation"
                }
                aria-pressed={talking}
              >
                <AudioLines size={19} />
              </button>
              <button
                className="send-button"
                type="submit"
                disabled={busy || uploadingAttachment || !question.trim()}
                aria-label="Send question"
              >
                <ArrowUp size={18} />
              </button>
            </div>
          </form>

          {error && (
            <div className="notice error" role="alert">
              {error}
            </div>
          )}
          {voice.note && (
            <div className="notice" role="status">
              {voice.note}
            </div>
          )}
          <p className="composer-note">
            Attached files are saved to My uploads for this demo identity.
            Verify source citations before acting.
          </p>
        </section>

        <aside className="context-panel" aria-label="Workspace inspector">
          <div className="inspector-block">
            <h3>Active access scope</h3>
            <p className="inspector-role">
              <Shield size={15} />
              <strong>{user.label}</strong>
            </p>
            <p>{ROLE_SCOPE[user.role]}</p>
          </div>

          <div className="inspector-block">
            <h3>Latest sources</h3>
            {latestReply?.sources.length ? (
              <ul className="inspector-sources">
                {latestReply.sources.map((src, idx) => (
                  <li key={idx}>
                    <FileText size={14} />
                    <span>{src}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p>Sources from your active reply appear here.</p>
            )}
          </div>

          <a className="document-link" href={docs}>
            <FileText size={17} />
            Open my uploads
            <ArrowUpRight size={15} />
          </a>
        </aside>
      </div>
    </div>
  );
}
