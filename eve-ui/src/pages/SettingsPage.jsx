import { useState, useEffect } from "react";
import { RotateCcw, Database, AlertTriangle, ExternalLink } from "lucide-react";
import { getStats, deleteProfile, getDrift } from "../lib/api.js";

export default function SettingsPage({ profile, onProfileReset }) {
  const [stats,         setStats]         = useState(null);
  const [drift,         setDrift]         = useState(null);
  const [confirmReset,  setConfirmReset]  = useState(false);
  const [resetting,     setResetting]     = useState(false);
  const [error,         setError]         = useState(null);

  useEffect(() => {
    getStats().then(setStats).catch(() => {});
    getDrift().then(setDrift).catch(() => {});
  }, []);

  async function handleReset() {
    setResetting(true);
    setError(null);
    try {
      await deleteProfile();
      onProfileReset();
    } catch (err) {
      setError(err.message);
      setResetting(false);
    }
  }

  return (
    <div style={styles.wrap}>
      <header style={styles.header}>
        <h1 style={styles.title}>Settings</h1>
      </header>

      <div style={styles.scrollArea}>
        <Section title="Your profile">
          <Row label="Name"    value={profile.name}         />
          <Row label="Subtype" value={profile.subtype_name} />
          <p style={styles.subtypeSummary}>{profile.summary}</p>
        </Section>

        {drift?.should_nudge && (
          <Section title="Pattern check">
            <div style={styles.driftAlert}>
              <AlertTriangle
                size={15}
                color="var(--color-warning)"
                style={{ flexShrink: 0, marginTop: 1 }}
              />
              <p style={styles.driftText}>{drift.reason}</p>
            </div>
          </Section>
        )}

        <Section title="Knowledge base">
          {stats ? (
            <>
              <Row label="Total chunks" value={stats.total_chunks} />
              {stats.by_subtype &&
                Object.entries(stats.by_subtype).map(([k, v]) => (
                  <Row key={k} label={k} value={v} muted />
                ))}
            </>
          ) : (
            <p style={styles.subtle}>
              <Database size={14} style={{ verticalAlign: "middle", marginRight: 6 }} />
              Loading…
            </p>
          )}
        </Section>

        <Section title="Reset">
          <p style={styles.warnText}>
            This deletes your current profile and you'll redo the intake questionnaire.
            Your symptom log and chat history are kept.
          </p>
          {!confirmReset ? (
            <button style={styles.dangerBtn} onClick={() => setConfirmReset(true)}>
              <RotateCcw size={15} /> Redo intake questionnaire
            </button>
          ) : (
            <div style={styles.confirmRow}>
              <button
                style={styles.dangerBtnConfirm}
                onClick={handleReset}
                disabled={resetting}
              >
                {resetting ? "Resetting…" : "Yes, reset my profile"}
              </button>
              <button style={styles.cancelBtn} onClick={() => setConfirmReset(false)}>
                Cancel
              </button>
            </div>
          )}
          {error && <p style={styles.errorText}>{error}</p>}
        </Section>

        <Section title="About">
          <p style={styles.subtle}>
            Eve runs entirely on your machine — Ollama for the language model,
            ChromaDB for research retrieval. Nothing is sent to the cloud.
          </p>
          <a
            href="https://pubmed.ncbi.nlm.nih.gov/"
            target="_blank"
            rel="noreferrer"
            style={styles.linkRow}
          >
            View source research on PubMed <ExternalLink size={13} />
          </a>
        </Section>
      </div>
    </div>
  );
}

function Section({ title, children }) {
  return (
    <div style={styles.section}>
      <h3 style={styles.sectionTitle}>{title}</h3>
      {children}
    </div>
  );
}

function Row({ label, value, muted }) {
  return (
    <div style={styles.row}>
      <span style={muted ? styles.rowLabelMuted : styles.rowLabel}>{label}</span>
      <span style={muted ? styles.rowValueMuted : styles.rowValue}>{value}</span>
    </div>
  );
}

const styles = {
  wrap:       { display: "flex", flexDirection: "column", height: "100%" },
  header:     { padding: "18px 28px", borderBottom: "1px solid var(--color-border)" },
  title:      { fontSize: 18, fontWeight: 500, margin: 0 },
  scrollArea: { flex: 1, overflowY: "auto", padding: "20px 28px" },
  section: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-lg)",
    padding:      "16px 18px",
    marginBottom: 16,
  },
  sectionTitle: { fontSize: 14, fontWeight: 500, margin: "0 0 10px" },
  row: {
    display:        "flex",
    justifyContent: "space-between",
    padding:        "6px 0",
    fontSize:       13.5,
  },
  rowLabel:      { color: "var(--color-text-secondary)" },
  rowValue:      { color: "var(--color-text-primary)", fontWeight: 500 },
  rowLabelMuted: { color: "var(--color-text-tertiary)", fontSize: 12.5 },
  rowValueMuted: { color: "var(--color-text-tertiary)", fontSize: 12.5 },
  subtypeSummary: {
    fontSize:   12.5,
    color:      "var(--color-text-tertiary)",
    marginTop:  8,
    lineHeight: 1.5,
  },
  subtle:   { fontSize: 13, color: "var(--color-text-secondary)", lineHeight: 1.6 },
  warnText: {
    fontSize:     13,
    color:        "var(--color-text-secondary)",
    lineHeight:   1.6,
    marginBottom: 12,
  },
  dangerBtn: {
    display:      "flex",
    alignItems:   "center",
    gap:          6,
    padding:      "9px 16px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border-strong)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-primary)",
    fontSize:     13.5,
    cursor:       "pointer",
  },
  confirmRow:       { display: "flex", gap: 8 },
  dangerBtnConfirm: {
    padding:      "9px 16px",
    borderRadius: "var(--radius-pill)",
    border:       "none",
    background:   "var(--color-danger)",
    color:        "#fff",
    fontSize:     13.5,
    cursor:       "pointer",
  },
  cancelBtn: {
    padding:      "9px 16px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border)",
    background:   "transparent",
    color:        "var(--color-text-secondary)",
    fontSize:     13.5,
    cursor:       "pointer",
  },
  driftAlert: {
    display:      "flex",
    gap:          8,
    background:   "var(--color-warning-bg)",
    borderRadius: "var(--radius-md)",
    padding:      "10px 12px",
  },
  driftText: {
    fontSize:   12.5,
    color:      "var(--color-text-secondary)",
    margin:     0,
    lineHeight: 1.5,
  },
  linkRow: {
    display:        "flex",
    alignItems:     "center",
    gap:            5,
    fontSize:       13,
    marginTop:      10,
    textDecoration: "none",
  },
  errorText: { color: "var(--color-danger)", fontSize: 12.5, marginTop: 8 },
};