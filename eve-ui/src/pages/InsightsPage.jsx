import { useState, useEffect } from "react";
import { LineChart as LineChartIcon, AlertTriangle } from "lucide-react";
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer,
} from "recharts";
import { getInsights, getDrift } from "../lib/api.js";

export default function InsightsPage() {
  const [days,    setDays]    = useState(14);
  const [report,  setReport]  = useState(null);
  const [drift,   setDrift]   = useState(null);
  const [loading, setLoading] = useState(true);
  const [error,   setError]   = useState(null);

  useEffect(() => {
    setLoading(true);
    Promise.all([getInsights(days), getDrift().catch(() => null)])
      .then(([r, d]) => {
        setReport(r);
        setDrift(d);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [days]);

  if (loading) return <div style={styles.wrap}><p style={styles.subtle}>Analysing your logs…</p></div>;
  if (error)   return <div style={styles.wrap}><p style={styles.errorText}>{error}</p></div>;

  return (
    <div style={styles.wrap}>
      <header style={styles.header}>
        <h1 style={styles.title}>Insights</h1>
        <div style={styles.pillRow}>
          {[7, 14, 30].map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              style={{ ...styles.dayPill, ...(days === d ? styles.dayPillActive : {}) }}
            >
              {d}d
            </button>
          ))}
        </div>
      </header>

      <div style={styles.scrollArea}>
        {!report?.has_enough_data ? (
          <EmptyState note={report?.notes?.[0]} />
        ) : (
          <>
            {drift?.should_nudge && <DriftBanner drift={drift} />}

            <StatRow report={report} />

            <Card title="Energy, mood & pain over time">
              <TrendChart series={report.series} />
            </Card>

            {report.cycle_patterns?.length > 0 && (
              <Card title="By cycle phase">
                {report.cycle_patterns.map((p) => (
                  <PhaseRow key={p.phase} phase={p} />
                ))}
              </Card>
            )}

            {report.habit_correlations?.length > 0 && (
              <Card title="Habits that coincide with different days">
                {report.habit_correlations.map((h, i) => (
                  <HabitRow key={i} habit={h} />
                ))}
              </Card>
            )}

            {report.top_symptoms?.length > 0 && (
              <Card title="Most frequent symptoms">
                <div style={styles.pillRow}>
                  {report.top_symptoms.map(([sym, count]) => (
                    <span key={sym} style={styles.symptomTag}>
                      {sym} <span style={styles.symptomCount}>{count}d</span>
                    </span>
                  ))}
                </div>
              </Card>
            )}

            <p style={styles.caveat}>
              These are patterns in your own logged data, not medical conclusions.
              Correlation isn't causation — short logging periods can show patterns
              that don't hold up over time.
            </p>
          </>
        )}
      </div>
    </div>
  );
}

function EmptyState({ note }) {
  return (
    <div style={styles.emptyState}>
      <LineChartIcon size={28} color="var(--color-text-tertiary)" />
      <p style={styles.subtle}>{note || "Log a few more days to unlock insights."}</p>
    </div>
  );
}

function DriftBanner({ drift }) {
  return (
    <div style={styles.driftBanner}>
      <AlertTriangle size={16} color="var(--color-warning)" style={{ flexShrink: 0, marginTop: 2 }} />
      <div>
        <p style={styles.driftTitle}>Your logged symptoms suggest a pattern shift</p>
        <p style={styles.driftText}>{drift.reason}</p>
        <p style={styles.driftCta}>Visit Settings to redo your intake questionnaire.</p>
      </div>
    </div>
  );
}

function StatRow({ report }) {
  const stats = [
    { label: "Energy", value: report.avg_energy },
    { label: "Mood",   value: report.avg_mood   },
    { label: "Pain",   value: report.avg_pain   },
    { label: "Stress", value: report.avg_stress },
  ];
  return (
    <div style={styles.statRow}>
      {stats.map((s) => (
        <div key={s.label} style={styles.statCard}>
          <p style={styles.statValue}>{s.value?.toFixed(1) ?? "–"}</p>
          <p style={styles.statLabel}>{s.label}</p>
        </div>
      ))}
    </div>
  );
}

function TrendChart({ series }) {
  if (!series || series.length === 0) return null;
  return (
    <div style={{ width: "100%", height: 220 }}>
      <ResponsiveContainer>
        <LineChart data={series} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--color-border)" />
          <XAxis dataKey="date" fontSize={11} stroke="var(--color-text-tertiary)" />
          <YAxis domain={[0, 5]} fontSize={11} stroke="var(--color-text-tertiary)" />
          <Tooltip
            contentStyle={{
              background:   "var(--color-bg-elevated)",
              border:       "1px solid var(--color-border)",
              borderRadius: 8,
              fontSize:     12,
            }}
          />
          <Line type="monotone" dataKey="energy" stroke="#7F77DD" strokeWidth={2} dot={false} />
          <Line type="monotone" dataKey="mood"   stroke="#1D9E75" strokeWidth={2} dot={false} />
          <Line type="monotone" dataKey="pain"   stroke="#D85A30" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
      <div style={styles.legend}>
        <LegendItem color="#7F77DD" label="Energy" />
        <LegendItem color="#1D9E75" label="Mood"   />
        <LegendItem color="#D85A30" label="Pain"   />
      </div>
    </div>
  );
}

function LegendItem({ color, label }) {
  return (
    <span style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12, color: "var(--color-text-secondary)" }}>
      <span style={{ width: 8, height: 8, borderRadius: 4, background: color }} />
      {label}
    </span>
  );
}

function PhaseRow({ phase }) {
  const labels = {
    period: "During period",
    early:  "Early cycle",
    mid:    "Mid cycle",
    late:   "Late cycle",
  };
  return (
    <div style={styles.phaseRow}>
      <span style={styles.phaseLabel}>{labels[phase.phase] || phase.phase}</span>
      <span style={styles.phaseStats}>
        energy {phase.avg_energy} · pain {phase.avg_pain}
        {phase.top_symptoms?.length > 0 && ` · ${phase.top_symptoms.join(", ")}`}
      </span>
    </div>
  );
}

function HabitRow({ habit }) {
  return (
    <div style={styles.habitRow}>
      <p style={styles.habitName}>{habit.habit}</p>
      <p style={styles.habitDetail}>
        {habit.days_with}d with vs {habit.days_without}d without ·{" "}
        energy {habit.energy_delta > 0 ? "+" : ""}{habit.energy_delta} ·{" "}
        mood {habit.mood_delta > 0 ? "+" : ""}{habit.mood_delta} ·{" "}
        pain {habit.pain_delta > 0 ? "+" : ""}{habit.pain_delta}
      </p>
    </div>
  );
}

function Card({ title, children }) {
  return (
    <div style={styles.card}>
      <h3 style={styles.cardTitle}>{title}</h3>
      {children}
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
  title:      { fontSize: 18, fontWeight: 500, margin: 0 },
  scrollArea: { flex: 1, overflowY: "auto", padding: "20px 28px" },
  card: {
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-lg)",
    padding:      "16px 18px",
    marginBottom: 16,
  },
  cardTitle:  { fontSize: 14, fontWeight: 500, margin: "0 0 12px" },
  statRow:    { display: "flex", gap: 10, marginBottom: 16 },
  statCard: {
    flex:         1,
    background:   "var(--color-bg-elevated)",
    border:       "1px solid var(--color-border)",
    borderRadius: "var(--radius-md)",
    padding:      "12px 0",
    textAlign:    "center",
  },
  statValue:  { fontSize: 20, fontWeight: 500, margin: 0 },
  statLabel:  { fontSize: 11.5, color: "var(--color-text-tertiary)", margin: "2px 0 0" },
  legend:     { display: "flex", gap: 14, justifyContent: "center", marginTop: 6 },
  phaseRow: {
    display:        "flex",
    justifyContent: "space-between",
    padding:        "8px 0",
    borderBottom:   "1px solid var(--color-border)",
    fontSize:       13,
  },
  phaseLabel:   { color: "var(--color-text-primary)" },
  phaseStats:   { color: "var(--color-text-tertiary)", fontSize: 12 },
  habitRow:     { padding: "8px 0", borderBottom: "1px solid var(--color-border)" },
  habitName:    { fontSize: 13, fontWeight: 500, margin: 0 },
  habitDetail:  { fontSize: 12, color: "var(--color-text-tertiary)", margin: "3px 0 0" },
  pillRow:      { display: "flex", flexWrap: "wrap", gap: 6 },
  symptomTag: {
    fontSize:     12.5,
    padding:      "5px 10px",
    borderRadius: "var(--radius-pill)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-secondary)",
  },
  symptomCount: { color: "var(--color-text-tertiary)", marginLeft: 3 },
  dayPill: {
    fontSize:     12.5,
    padding:      "5px 12px",
    borderRadius: "var(--radius-pill)",
    border:       "1px solid var(--color-border)",
    background:   "var(--color-bg-subtle)",
    color:        "var(--color-text-secondary)",
    cursor:       "pointer",
  },
  dayPillActive: {
    borderColor: "var(--color-accent-border)",
    background:  "var(--color-accent-bg)",
    color:       "var(--color-accent)",
  },
  caveat: {
    fontSize:   12,
    color:      "var(--color-text-tertiary)",
    lineHeight: 1.6,
    padding:    "0 4px",
  },
  emptyState: {
    display:       "flex",
    flexDirection: "column",
    alignItems:    "center",
    gap:           10,
    padding:       "60px 20px",
    textAlign:     "center",
  },
  driftBanner: {
    display:      "flex",
    gap:          10,
    padding:      "14px 16px",
    borderRadius: "var(--radius-lg)",
    background:   "var(--color-warning-bg)",
    marginBottom: 16,
  },
  driftTitle: { fontSize: 13.5, fontWeight: 500, margin: 0, color: "var(--color-text-primary)" },
  driftText:  { fontSize: 12.5, color: "var(--color-text-secondary)", margin: "4px 0" },
  driftCta:   { fontSize: 12, color: "var(--color-warning)", margin: 0 },
  subtle:     { color: "var(--color-text-secondary)", fontSize: 14 },
  errorText:  { color: "var(--color-danger)", padding: 28 },
};