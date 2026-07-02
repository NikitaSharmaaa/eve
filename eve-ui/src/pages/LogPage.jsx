import { useState, useEffect } from "react";
import { Check, Loader2 } from "lucide-react";
import { getTodaySymptoms, saveSymptoms, getSymptomVocabulary } from "../lib/api.js";

const SCALE_FIELDS = [
  { key: "energy", label: "Energy", low: "Exhausted", high: "Great" },
  { key: "mood", label: "Mood", low: "Very low", high: "Great" },
  { key: "stress", label: "Stress", low: "None", high: "Severe" },
  { key: "pain", label: "Pain / cramps", low: "None", high: "Severe" },
  { key: "sleep_quality", label: "Sleep quality", low: "Terrible", high: "Excellent" },
];

export default function LogPage() {
  const [vocabulary, setVocabulary] = useState({});
  const [entry,      setEntry]      = useState(defaultEntry());
  const [loading,    setLoading]    = useState(true);
  const [saving,     setSaving]     = useState(false);
  const [saved,      setSaved]      = useState(false);
  const [error,      setError]      = useState(null);

  useEffect(() => {
    Promise.all([getSymptomVocabulary(), getTodaySymptoms().catch(() => null)])
      .then(([vocab, today]) => {
        setVocabulary(vocab.groups || {});
        if (today) setEntry({ ...defaultEntry(), ...today });
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  function update(field, value) {
    setEntry((e) => ({ ...e, [field]: value }));
    setSaved(false);
  }

  function toggleSymptom(symptom) {
    setEntry((e) => {
      const has = e.symptoms.includes(symptom);
      return {
        ...e,
        symptoms: has
          ? e.symptoms.filter((s) => s !== symptom)
          : [...e.symptoms, symptom],
      };
    });
    setSaved(false);
  }

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await saveSymptoms(entry);
      setSaved(true);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return <div style={styles.wrap}><p style={styles.subtle}>Loading…</p></div>;
  }

  return (
    <div style={styles.wrap}>
      <header style={styles.header}>
        <h1 style={styles.title}>Today's log</h1>
        <span style={styles.date}>
          {new Date().toLocaleDateString(undefined, {
            weekday: "long", month: "short", day: "numeric",
          })}
        </span>
      </header>

      <div style={styles.scrollArea}>
        <Section title="Cycle">
          <label style={styles.checkboxRow}>
            <input
              type="checkbox"
              checked={entry.period}
              onChange={(e) => update("period", e.target.checked)}
            />
            Period today
          </label>
          {entry.period && (
            <div style={styles.pillRow}>
              {["light", "medium", "heavy"].map((flow) => (
                <Pill
                  key={flow}
                  active={entry.period_flow === flow}
                  onClick={() => update("period_flow", flow)}
                >
                  {flow}
                </Pill>
              ))}
            </div>
          )}
          <div style={{ marginTop: 10 }}>
            <label style={styles.smallLabel}>Cycle day (optional)</label>
            <input
              type="number"
              min="1"
              max="45"
              style={styles.numberInput}
              value={entry.cycle_day || ""}
              onChange={(e) => update("cycle_day", parseInt(e.target.value) || 0)}
            />
          </div>
        </Section>

        <Section title="How you feel">
          {SCALE_FIELDS.map((f) => (
            <ScaleInput
              key={f.key}
              {...f}
              value={entry[f.key]}
              onChange={(v) => update(f.key, v)}
            />
          ))}
          <div style={{ marginTop: 6 }}>
            <label style={styles.smallLabel}>Hours of sleep</label>
            <input
              type="number"
              step="0.5"
              style={styles.numberInput}
              value={entry.sleep_hours || ""}
              onChange={(e) => update("sleep_hours", parseFloat(e.target.value) || 0)}
            />
          </div>
        </Section>

        <Section title="Symptoms today">
          {Object.entries(vocabulary).map(([group, symptoms]) => (
            <div key={group} style={{ marginBottom: 10 }}>
              <p style={styles.groupLabel}>{group}</p>
              <div style={styles.pillRow}>
                {symptoms.map((s) => (
                  <Pill
                    key={s}
                    active={entry.symptoms.includes(s)}
                    onClick={() => toggleSymptom(s)}
                  >
                    {s}
                  </Pill>
                ))}
              </div>
            </div>
          ))}
        </Section>

        <Section title="Lifestyle">
          <label style={styles.smallLabel}>Exercise</label>
          <div style={styles.pillRow}>
            {["none", "light (walk/yoga)", "moderate (30+ min)", "intense (gym/run)"].map((ex) => (
              <Pill
                key={ex}
                active={entry.exercise === ex}
                onClick={() => update("exercise", ex)}
              >
                {ex}
              </Pill>
            ))}
          </div>

          <label style={styles.smallLabel}>Supplements taken</label>
          <input
            style={styles.textInput}
            placeholder="e.g. inositol 2g, vitamin D"
            value={entry.supplements}
            onChange={(e) => update("supplements", e.target.value)}
          />

          <label style={styles.smallLabel}>Diet notes</label>
          <input
            style={styles.textInput}
            placeholder="e.g. low-GI day, lots of sugar"
            value={entry.diet_notes}
            onChange={(e) => update("diet_notes", e.target.value)}
          />

          <label style={styles.smallLabel}>Anything else?</label>
          <textarea
            style={styles.textarea}
            value={entry.notes}
            onChange={(e) => update("notes", e.target.value)}
          />
        </Section>

        {error && <p style={styles.errorText}>{error}</p>}
      </div>

      <div style={styles.footer}>
        <button style={styles.saveBtn} onClick={handleSave} disabled={saving}>
          {saving ? <Loader2 size={16} className="spin" /> : saved ? <Check size={16} /> : null}
          {saving ? "Saving…" : saved ? "Saved" : "Save today's log"}
        </button>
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

function ScaleInput({ label, low, high, value, onChange }) {
  return (
    <div style={{ marginBottom: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
        <span style={styles.smallLabel}>{label}</span>
        <span style={{ fontSize: 12, color: "var(--color-text-tertiary)" }}>
          {low} → {high}
        </span>
      </div>
      <div style={{ display: "flex", gap: 6 }}>
        {[1, 2, 3, 4, 5].map((n) => (
          <button
            key={n}
            onClick={() => onChange(n)}
            style={{
              ...styles.scaleBtn,
              ...(value === n ? styles.scaleBtnActive : {}),
            }}
          >
            {n}
          </button>
        ))}
      </div>
    </div>
  );
}

function Pill({ active, onClick, children }) {
  return (
    <button
      onClick={onClick}
      style={{ ...styles.pill, ...(active ? styles.pillActive : {}) }}
    >
      {children}
    </button>
  );
}

function defaultEntry() {
  return {
    period:       false,
    period_flow:  "",
    cycle_day:    0,
    energy:       0,
    mood:         0,
    stress:       0,
    pain:         0,
    sleep_quality: 0,
    sleep_hours:  0,
    symptoms:     [],
    exercise:     "",
    supplements:  "",
    diet_notes:   "",
    water_litres: 0,
    notes:        "",
  };
}

const styles = {
  wrap:        { display: "flex", flexDirection: "column", height: "100%" },
  header: {
    display:        "flex",
    alignItems:     "center",
    justifyContent: "space-between",
    padding:        "18px 28px",
    borderBottom:   "1px solid var(--color-border)",
  },
  title:       { fontSize: 18, fontWeight: 500, margin: 0 },
  date:        { fontSize: 13, color: "var(--color-text-tertiary)" },
  scrollArea:  { flex: 1, overflowY: "auto", padding: "20px 28px" },
  section: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-lg)",
    padding:      "16px 18px",
    marginBottom: 16,
  },
  sectionTitle: { fontSize: 14, fontWeight: 500, margin: "0 0 12px" },
  smallLabel: {
    display:      "block",
    fontSize:     12.5,
    color:        "var(--color-text-secondary)",
    marginBottom: 6,
    marginTop:    10,
  },
  groupLabel:   { fontSize: 12, color: "var(--color-text-tertiary)", margin: "0 0 6px" },
  checkboxRow:  { display: "flex", alignItems: "center", gap: 8, fontSize: 14 },
  pillRow:      { display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 4 },
  pill: {
    padding:      "6px 12px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-secondary)",
    fontSize:     12.5,
    cursor:       "pointer",
  },
  pillActive: {
    borderColor: "var(--color-accent-border)",
    background:  "var(--color-accent-bg)",
    color:       "var(--color-accent)",
  },
  scaleBtn: {
    flex:         1,
    padding:      "8px 0",
    borderRadius: "var(--radius-md)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-secondary)",
    fontSize:     13,
    cursor:       "pointer",
  },
  scaleBtnActive: {
    borderColor: "var(--color-accent-border)",
    background:  "var(--color-accent)",
    color:       "var(--color-bg-elevated)",
  },
  numberInput: {
    width:        100,
    padding:      "8px 10px",
    borderRadius: "var(--radius-md)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-primary)",
    fontSize:     13,
  },
  textInput: {
    width:        "100%",
    padding:      "9px 12px",
    borderRadius: "var(--radius-md)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-primary)",
    fontSize:     13,
    boxSizing:    "border-box",
  },
  textarea: {
    width:        "100%",
    minHeight:    60,
    padding:      "9px 12px",
    borderRadius: "var(--radius-md)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-primary)",
    fontSize:     13,
    resize:       "vertical",
    boxSizing:    "border-box",
  },
  footer:  { padding: "14px 28px", borderTop: "1px solid var(--color-border)" },
  saveBtn: {
    width:          "100%",
    display:        "flex",
    alignItems:     "center",
    justifyContent: "center",
    gap:            6,
    padding:        "12px 0",
    borderRadius:   "var(--radius-pill)",
    border:         "none",
    background:     "var(--color-accent)",
    color:          "var(--color-bg-elevated)",
    fontSize:       14,
    fontWeight:     500,
    cursor:         "pointer",
  },
  subtle:    { color: "var(--color-text-secondary)", padding: 28 },
  errorText: { color: "var(--color-danger)", fontSize: 13 },
};