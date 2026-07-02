import { useState, useEffect } from "react";
import { Flower2, ArrowRight, ArrowLeft } from "lucide-react";
import { getQuestions, submitIntake } from "../lib/api.js";

// Steps: "welcome" -> "name" -> question 0..N-1 -> "result"
export default function OnboardingPage({ onComplete }) {
  const [stage, setStage] = useState("welcome");
  const [questions, setQuestions] = useState([]);
  const [qIndex, setQIndex] = useState(0);
  const [answers, setAnswers] = useState({});
  const [name, setName] = useState("");
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    getQuestions()
      .then((data) => setQuestions(data.questions))
      .catch((err) => setError(err.message));
  }, []);

  function selectAnswer(questionId, optionIndex) {
    setAnswers((prev) => ({ ...prev, [questionId]: optionIndex }));
    // auto-advance after a short delay so the selection is visible
    setTimeout(() => {
      if (qIndex < questions.length - 1) {
        setQIndex((i) => i + 1);
      } else {
        finishIntake({ ...answers, [questionId]: optionIndex });
      }
    }, 200);
  }

  async function finishIntake(finalAnswers) {
    setLoading(true);
    setError(null);
    try {
      const res = await submitIntake(finalAnswers, name || "there");
      setResult(res);
      setStage("result");
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  if (stage === "welcome") {
    return (
      <Centered>
        <Flower2 size={36} color="var(--color-accent)" />
        <h1 style={styles.h1}>Welcome to Eve</h1>
        <p style={styles.lead}>
          A research-grounded companion for PCOS/PCOD — personalized to your
          symptoms, not generic advice.
        </p>
        <p style={styles.subtle}>
          This takes about 3 minutes. Your answers stay on your device.
        </p>
        <button style={styles.primaryBtn} onClick={() => setStage("name")}>
          Get started <ArrowRight size={16} />
        </button>
      </Centered>
    );
  }

  if (stage === "name") {
    return (
      <Centered>
        <h2 style={styles.h2}>What should Eve call you?</h2>
        <input
          autoFocus
          style={styles.input}
          placeholder="Your name or nickname"
          value={name}
          onChange={(e) => setName(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && name.trim() && setStage("questions")}
        />
        <button
          style={styles.primaryBtn}
          disabled={!name.trim()}
          onClick={() => setStage("questions")}
        >
          Continue <ArrowRight size={16} />
        </button>
      </Centered>
    );
  }

  if (stage === "questions") {
    if (error) return <Centered><p style={styles.error}>{error}</p></Centered>;
    if (questions.length === 0) return <Centered><p>Loading questions…</p></Centered>;

    const q = questions[qIndex];
    const progress = ((qIndex + 1) / questions.length) * 100;

    return (
      <Centered wide>
        <div style={styles.progressTrack}>
          <div style={{ ...styles.progressFill, width: `${progress}%` }} />
        </div>
        <p style={styles.qCounter}>Question {qIndex + 1} of {questions.length}</p>
        <h2 style={styles.h2}>{q.text}</h2>

        <div style={styles.optionList}>
          {q.options.map((opt, i) => (
            <button
              key={i}
              style={{
                ...styles.optionBtn,
                ...(answers[q.id] === i ? styles.optionBtnSelected : {}),
              }}
              onClick={() => selectAnswer(q.id, i)}
            >
              {opt}
            </button>
          ))}
        </div>

        {qIndex > 0 && (
          <button style={styles.backBtn} onClick={() => setQIndex((i) => i - 1)}>
            <ArrowLeft size={14} /> Back
          </button>
        )}

        {loading && <p style={styles.subtle}>Scoring your answers…</p>}
      </Centered>
    );
  }

  if (stage === "result") {
    return (
      <Centered wide>
        <Flower2 size={32} color="var(--color-accent)" />
        <h2 style={styles.h2}>{result.subtype_name}</h2>
        <p style={styles.lead}>{result.summary}</p>

        {result.subtype !== "unlikely_pcos" && (
          <>
            <ResultBar scores={result.scores} />
            <div style={styles.resultDetail}>
              <p><strong style={{ fontWeight: 500 }}>Common symptoms:</strong> {result.common}</p>
              <p><strong style={{ fontWeight: 500 }}>Research focus:</strong> {result.focus}</p>
            </div>
          </>
        )}

        {result.subtype === "unlikely_pcos" && (
          <p style={styles.subtle}>{result.focus}</p>
        )}

        <button style={styles.primaryBtn} onClick={onComplete}>
          Start using Eve <ArrowRight size={16} />
        </button>
      </Centered>
    );
  }

  return null;
}

function ResultBar({ scores }) {
  const max = Math.max(...Object.values(scores), 1);
  const labels = {
    HA: "Hyperandrogenic",
    OB_metabolic: "Metabolic",
    reproductive: "Reproductive",
    general: "Mixed/general",
  };
  return (
    <div style={{ width: "100%", marginTop: 8, marginBottom: 8 }}>
      {Object.entries(scores)
        .sort((a, b) => b[1] - a[1])
        .map(([key, value]) => (
          <div key={key} style={{ marginBottom: 8 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "var(--color-text-secondary)", marginBottom: 3 }}>
              <span>{labels[key] || key}</span>
              <span>{value}</span>
            </div>
            <div style={{ height: 6, background: "var(--color-bg-subtle)", borderRadius: 3 }}>
              <div style={{
                height: "100%",
                width: `${(value / max) * 100}%`,
                background: "var(--color-accent)",
                borderRadius: 3,
                transition: "width 0.4s ease",
              }} />
            </div>
          </div>
        ))}
    </div>
  );
}

function Centered({ children, wide }) {
  return (
    <div style={styles.page}>
      <div style={{ ...styles.card, ...(wide ? { maxWidth: 560 } : {}) }}>
        {children}
      </div>
    </div>
  );
}

const styles = {
  page: {
    height: "100vh",
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
    background: "var(--color-bg)",
    padding: 24,
  },
  card: {
    maxWidth: 420,
    width: "100%",
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    gap: 14,
    textAlign: "center",
  },
  h1: { fontSize: 24, fontWeight: 500, margin: "8px 0 0" },
  h2: { fontSize: 19, fontWeight: 500, margin: "4px 0 0", lineHeight: 1.4 },
  lead: { fontSize: 15, color: "var(--color-text-secondary)", lineHeight: 1.6, margin: 0 },
  subtle: { fontSize: 13, color: "var(--color-text-tertiary)", margin: 0 },
  error: { color: "var(--color-danger)", fontSize: 14 },
  primaryBtn: {
    display: "flex",
    alignItems: "center",
    gap: 6,
    marginTop: 10,
    padding: "11px 22px",
    borderRadius: "var(--radius-pill)",
    border: "none",
    background: "var(--color-accent)",
    color: "var(--color-bg-elevated)",
    fontSize: 14,
    fontWeight: 500,
  },
  backBtn: {
    display: "flex",
    alignItems: "center",
    gap: 4,
    marginTop: 4,
    padding: "6px 10px",
    borderRadius: "var(--radius-md)",
    border: "none",
    background: "transparent",
    color: "var(--color-text-tertiary)",
    fontSize: 13,
  },
  input: {
    width: "100%",
    padding: "11px 14px",
    borderRadius: "var(--radius-md)",
    border: "1px solid var(--color-border-strong)",
    background: "var(--color-bg-elevated)",
    color: "var(--color-text-primary)",
    fontSize: 15,
    outline: "none",
  },
  progressTrack: {
    width: "100%",
    height: 4,
    background: "var(--color-bg-subtle)",
    borderRadius: 2,
    overflow: "hidden",
  },
  progressFill: {
    height: "100%",
    background: "var(--color-accent)",
    transition: "width 0.3s ease",
  },
  qCounter: {
    fontSize: 12,
    color: "var(--color-text-tertiary)",
    margin: "8px 0 0",
  },
  optionList: {
    display: "flex",
    flexDirection: "column",
    gap: 8,
    width: "100%",
    marginTop: 8,
  },
  optionBtn: {
    width: "100%",
    textAlign: "left",
    padding: "12px 16px",
    borderRadius: "var(--radius-md)",
    border: "1px solid var(--color-border)",
    background: "var(--color-bg-elevated)",
    color: "var(--color-text-primary)",
    fontSize: 14,
    transition: "border-color 0.15s, background 0.15s",
  },
  optionBtnSelected: {
    borderColor: "var(--color-accent-border)",
    background: "var(--color-accent-bg)",
    color: "var(--color-accent)",
  },
  resultDetail: {
    width: "100%",
    textAlign: "left",
    fontSize: 13,
    color: "var(--color-text-secondary)",
    lineHeight: 1.6,
    background: "var(--color-bg-subtle)",
    borderRadius: "var(--radius-md)",
    padding: "12px 14px",
  },
};
