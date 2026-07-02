import { useState, useRef, useEffect } from "react";
import { Send, FileText, Loader2 } from "lucide-react";
import { streamChat } from "../lib/api.js";

export default function ChatPage({ profile }) {
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      text: `Hi ${profile.name}! I'm Eve. Ask me anything about PCOS — I'll answer using real research, filtered to your subtype (${profile.subtype_name}).`,
      chunks: [],
    },
  ]);
  const [input,   setInput]   = useState("");
  const [sending, setSending] = useState(false);
  const [error,   setError]   = useState(null);
  const scrollRef = useRef(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  async function handleSend() {
    const text = input.trim();
    if (!text || sending) return;

    setInput("");
    setError(null);
    setMessages((m) => [...m, { role: "user", text }]);
    setMessages((m) => [...m, { role: "assistant", text: "", chunks: [], streaming: true }]);
    setSending(true);

    try {
      await streamChat(
        text,
        profile.subtype_filter,
        // onToken
        (token) => {
          setMessages((m) => {
            const copy = [...m];
            const last = copy[copy.length - 1];
            copy[copy.length - 1] = { ...last, text: last.text + token };
            return copy;
          });
        },
        // onSources
        (chunks) => {
          setMessages((m) => {
            const copy = [...m];
            copy[copy.length - 1] = { ...copy[copy.length - 1], chunks };
            return copy;
          });
        },
      );

      // Mark streaming done
      setMessages((m) => {
        const copy = [...m];
        copy[copy.length - 1] = { ...copy[copy.length - 1], streaming: false };
        return copy;
      });

    } catch (err) {
      setError(err.message);
      setMessages((m) => m.slice(0, -1));
    } finally {
      setSending(false);
    }
  }

  return (
    <div style={styles.wrap}>
      <header style={styles.header}>
        <h1 style={styles.title}>Chat</h1>
        <span style={styles.filterBadge}>
          {profile.subtype_filter
            ? `Filtered: ${profile.subtype_filter}`
            : "No subtype filter"}
        </span>
      </header>

      <div style={styles.scrollArea} ref={scrollRef}>
        {messages.map((m, i) => (
          <MessageBubble key={i} message={m} />
        ))}
        {error && <p style={styles.errorText}>{error}</p>}
      </div>

      <div style={styles.inputBar}>
        <input
          style={styles.input}
          placeholder="Ask about symptoms, diet, supplements…"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleSend()}
          disabled={sending}
        />
        <button
          style={styles.sendBtn}
          onClick={handleSend}
          disabled={sending || !input.trim()}
        >
          {sending ? <Loader2 size={18} className="spin" /> : <Send size={18} />}
        </button>
      </div>
    </div>
  );
}

function MessageBubble({ message }) {
  const isUser = message.role === "user";
  return (
    <div style={{
      display:       "flex",
      justifyContent: isUser ? "flex-end" : "flex-start",
      marginBottom:  14,
    }}>
      <div style={{ maxWidth: "78%" }}>
        <div style={isUser ? styles.bubbleUser : styles.bubbleAssistant}>
          {message.text || (message.streaming ? "…" : "")}
        </div>
        {!isUser && message.chunks && message.chunks.length > 0 && (
          <RetrievedSources chunks={message.chunks} />
        )}
      </div>
    </div>
  );
}

function RetrievedSources({ chunks }) {
  const [open, setOpen] = useState(false);
  return (
    <div style={styles.sourcesWrap}>
      <button style={styles.sourcesToggle} onClick={() => setOpen((o) => !o)}>
        <FileText size={13} />
        {chunks.length} source{chunks.length !== 1 ? "s" : ""} {open ? "▲" : "▼"}
      </button>
      {open && (
        <div style={styles.sourcesList}>
          {chunks.map((c, i) => (
            <a
              key={i}
              href={c.source}
              target="_blank"
              rel="noreferrer"
              style={styles.sourceItem}
            >
              <span style={styles.sourceTitle}>{c.title}</span>
              <span style={styles.sourceMeta}>
                PMID {c.pmid} · {c.year} · {c.subtype_tag}
              </span>
            </a>
          ))}
        </div>
      )}
    </div>
  );
}

const styles = {
  wrap: { display: "flex", flexDirection: "column", height: "100%" },
  header: {
    display:        "flex",
    alignItems:     "center",
    justifyContent: "space-between",
    padding:        "18px 28px",
    borderBottom:   "1px solid var(--color-border)",
  },
  title:       { fontSize: 18, fontWeight: 500, margin: 0 },
  filterBadge: {
    fontSize:     12,
    padding:      "4px 10px",
    borderRadius: "var(--radius-pill)",
    background:   "var(--color-accent-bg)",
    color:        "var(--color-accent)",
  },
  scrollArea: { flex: 1, overflowY: "auto", padding: "20px 28px" },
  inputBar: {
    display:     "flex",
    gap:         8,
    padding:     "16px 28px",
    borderTop:   "1px solid var(--color-border)",
  },
  input: {
    flex:         1,
    padding:      "12px 16px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border-strong)",
    background:   "var(--color-bg-elevated)",
    color:        "var(--color-text-primary)",
    fontSize:     14,
    outline:      "none",
  },
  sendBtn: {
    width:          44,
    height:         44,
    borderRadius:   "50%",
    border:         "none",
    background:     "var(--color-accent)",
    color:          "var(--color-bg-elevated)",
    display:        "flex",
    alignItems:     "center",
    justifyContent: "center",
    cursor:         "pointer",
  },
  bubbleUser: {
    background:   "var(--color-accent)",
    color:        "var(--color-bg-elevated)",
    padding:      "10px 16px",
    borderRadius: "16px 16px 4px 16px",
    fontSize:     14,
    lineHeight:   1.55,
    whiteSpace:   "pre-wrap",
  },
  bubbleAssistant: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    color:        "var(--color-text-primary)",
    padding:      "12px 16px",
    borderRadius: "16px 16px 16px 4px",
    fontSize:     14,
    lineHeight:   1.6,
    whiteSpace:   "pre-wrap",
  },
  sourcesWrap:   { marginTop: 6 },
  sourcesToggle: {
    display:    "flex",
    alignItems: "center",
    gap:        5,
    fontSize:   12,
    color:      "var(--color-text-tertiary)",
    background: "none",
    border:     "none",
    padding:    "2px 4px",
    cursor:     "pointer",
  },
  sourcesList: { display: "flex", flexDirection: "column", gap: 6, marginTop: 6 },
  sourceItem: {
    display:        "flex",
    flexDirection:  "column",
    padding:        "8px 10px",
    borderRadius:   "var(--radius-md)",
    background:     "var(--color-bg-subtle)",
    textDecoration: "none",
  },
  sourceTitle: { fontSize: 12.5, color: "var(--color-text-primary)" },
  sourceMeta:  { fontSize: 11, color: "var(--color-text-tertiary)", marginTop: 2 },
  errorText:   { color: "var(--color-danger)", fontSize: 13, textAlign: "center" },
};