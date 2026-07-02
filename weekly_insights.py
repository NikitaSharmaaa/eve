"""
weekly_insights.py
-------------------
Analyses 7-14 days of symptom_log.json and surfaces patterns
a person logging day-to-day can't easily see themselves.

Three kinds of pattern:
  1. Cycle correlations   — do symptoms cluster around certain cycle days?
  2. Habit correlations   — do logged habits (diet/supplements/exercise)
                             coincide with better or worse days?
  3. Trend                — is energy/mood/pain improving, worsening, or flat?

Designed to be read by a human directly, and also to be summarised
by the LLM in eve.py (machine-readable dict + a human report string).

Usage:
    python weekly_insights.py              # last 14 days
    python weekly_insights.py --days 7      # last 7 days only

Public API (used by eve.py):
    generate_report(days=14) -> InsightsReport
    report.to_text()         -> human-readable string
"""

import json
import argparse
import statistics
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta

from symptom_tracker import DailyEntry, get_recent

# ── Minimum data requirements ─────────────────────────────────────────────────
# Correlations on tiny samples are noise, not insight. We refuse to claim a
# pattern unless there's enough data to support it.

MIN_ENTRIES_FOR_REPORT      = 4   # need at least this many days logged at all
MIN_ENTRIES_FOR_CORRELATION = 3   # need at least this many days in each group to compare


@dataclass
class HabitCorrelation:
    habit:          str     # e.g. "exercise: moderate (30+ min)"
    days_with:      int
    days_without:   int
    avg_energy_with:    float
    avg_energy_without: float
    avg_mood_with:      float
    avg_mood_without:   float
    avg_pain_with:      float
    avg_pain_without:   float

    def energy_delta(self) -> float:
        return round(self.avg_energy_with - self.avg_energy_without, 2)

    def mood_delta(self) -> float:
        return round(self.avg_mood_with - self.avg_mood_without, 2)

    def pain_delta(self) -> float:
        # Negative delta = less pain on days WITH the habit = good
        return round(self.avg_pain_with - self.avg_pain_without, 2)

    def is_notable(self) -> bool:
        """A correlation worth mentioning: at least one metric shifts by 0.5+."""
        return (
            abs(self.energy_delta()) >= 0.5
            or abs(self.mood_delta())  >= 0.5
            or abs(self.pain_delta())  >= 0.5
        )


@dataclass
class CyclePattern:
    phase:        str    # "early" (cd 1-7) / "mid" (8-18) / "late" (19+) / "period"
    day_count:    int
    avg_energy:   float
    avg_mood:     float
    avg_pain:     float
    top_symptoms: list[str] = field(default_factory=list)


@dataclass
class Trend:
    metric:       str     # "energy" / "mood" / "pain"
    direction:    str     # "improving" / "worsening" / "stable"
    first_half_avg:  float
    second_half_avg: float


@dataclass
class InsightsReport:
    period_days:        int
    entries_analysed:   int
    date_range:          str
    has_enough_data:    bool

    avg_energy:  float = 0.0
    avg_mood:    float = 0.0
    avg_pain:    float = 0.0
    avg_stress:  float = 0.0

    trends:              list[Trend]              = field(default_factory=list)
    habit_correlations:  list[HabitCorrelation]   = field(default_factory=list)
    cycle_patterns:       list[CyclePattern]       = field(default_factory=list)
    top_symptoms:        list[tuple]              = field(default_factory=list)
    notes:               list[str]                = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_text(self) -> str:
        """Human-readable plain-language summary."""
        return build_text_summary(self)


# ── Data loading ──────────────────────────────────────────────────────────────

def load_entries(days: int) -> list[DailyEntry]:
    """Loads the last `days` entries as DailyEntry objects, oldest first."""
    raw = get_recent(days)
    entries = [DailyEntry.from_dict(r) for r in raw]
    entries.sort(key=lambda e: e.date)   # oldest first for trend analysis
    return entries


# ── Cycle phase bucketing ─────────────────────────────────────────────────────

def cycle_phase(entry: DailyEntry) -> str:
    """
    Buckets a day into a cycle phase based on cycle_day and period flag.
    Buckets are intentionally coarse — with only 1-2 cycles of data,
    fine-grained day-by-day analysis would be noise.
    """
    if entry.period:
        return "period"
    if entry.cycle_day <= 0:
        return "unknown"
    if entry.cycle_day <= 7:
        return "early"      # follicular
    if entry.cycle_day <= 18:
        return "mid"        # ovulatory
    return "late"            # luteal


# ── Habit correlation analysis ────────────────────────────────────────────────

def _avg(values: list[float]) -> float:
    return round(statistics.mean(values), 2) if values else 0.0


def analyse_habit(
    entries: list[DailyEntry],
    habit_name: str,
    has_habit_fn,
) -> HabitCorrelation | None:
    """
    Splits entries into "days with this habit" vs "days without",
    and compares average energy/mood/pain between the two groups.

    has_habit_fn: a function(entry) -> bool that decides group membership.
    Returns None if either group has too few days to compare meaningfully.
    """
    with_habit    = [e for e in entries if has_habit_fn(e)]
    without_habit = [e for e in entries if not has_habit_fn(e)]

    if len(with_habit) < MIN_ENTRIES_FOR_CORRELATION or len(without_habit) < MIN_ENTRIES_FOR_CORRELATION:
        return None

    rated_with    = [e for e in with_habit    if e.is_complete()]
    rated_without = [e for e in without_habit if e.is_complete()]

    if not rated_with or not rated_without:
        return None

    return HabitCorrelation(
        habit               = habit_name,
        days_with           = len(with_habit),
        days_without        = len(without_habit),
        avg_energy_with     = _avg([e.energy for e in rated_with]),
        avg_energy_without  = _avg([e.energy for e in rated_without]),
        avg_mood_with       = _avg([e.mood   for e in rated_with]),
        avg_mood_without    = _avg([e.mood   for e in rated_without]),
        avg_pain_with       = _avg([e.pain   for e in rated_with]),
        avg_pain_without    = _avg([e.pain   for e in rated_without]),
    )


def find_habit_correlations(entries: list[DailyEntry]) -> list[HabitCorrelation]:
    """
    Tests a fixed set of habit hypotheses against the data.
    Only returns correlations that are both statistically supportable
    (enough days in each group) and notable (a real difference in metrics).
    """
    candidates = [
        ("exercise: any movement",
         lambda e: e.exercise not in ("", "none")),

        ("exercise: moderate or intense",
         lambda e: e.exercise in ("moderate (30+ min)", "intense (gym/run)")),

        ("supplements logged",
         lambda e: bool(e.supplements.strip())),

        ("low-GI / controlled diet day",
         lambda e: "low-gi" in e.diet_notes.lower() or "low gi" in e.diet_notes.lower()),

        ("high sugar / indulgent diet day",
         lambda e: any(w in e.diet_notes.lower() for w in ["sugar", "junk", "treat", "dessert"])),

        ("good sleep (7+ hours)",
         lambda e: e.sleep_hours >= 7),

        ("poor sleep (under 6 hours)",
         lambda e: 0 < e.sleep_hours < 6),

        ("water intake 2L+",
         lambda e: e.water_litres >= 2.0),
    ]

    results = []
    for name, fn in candidates:
        corr = analyse_habit(entries, name, fn)
        if corr and corr.is_notable():
            results.append(corr)

    return results


# ── Cycle pattern analysis ────────────────────────────────────────────────────

def find_cycle_patterns(entries: list[DailyEntry]) -> list[CyclePattern]:
    """
    Groups entries by cycle phase and computes averages per phase.
    Only includes phases with enough data points.
    """
    phases: dict[str, list[DailyEntry]] = {}
    for e in entries:
        phase = cycle_phase(e)
        if phase == "unknown":
            continue
        phases.setdefault(phase, []).append(e)

    patterns = []
    for phase, group in phases.items():
        rated = [e for e in group if e.is_complete()]
        if len(rated) < MIN_ENTRIES_FOR_CORRELATION:
            continue

        # Most common symptoms in this phase
        sym_counts: dict[str, int] = {}
        for e in group:
            for s in e.symptoms:
                sym_counts[s] = sym_counts.get(s, 0) + 1
        top = sorted(sym_counts.items(), key=lambda x: x[1], reverse=True)[:3]

        patterns.append(CyclePattern(
            phase        = phase,
            day_count    = len(group),
            avg_energy   = _avg([e.energy for e in rated]),
            avg_mood     = _avg([e.mood   for e in rated]),
            avg_pain     = _avg([e.pain   for e in rated]),
            top_symptoms = [s for s, _ in top],
        ))

    return patterns


# ── Trend analysis ────────────────────────────────────────────────────────────

def find_trends(entries: list[DailyEntry]) -> list[Trend]:
    """
    Splits the period in half (oldest half vs newest half) and compares
    averages to detect whether things are improving, worsening, or stable.
    """
    rated = [e for e in entries if e.is_complete()]
    if len(rated) < MIN_ENTRIES_FOR_CORRELATION * 2:
        return []

    mid = len(rated) // 2
    first_half, second_half = rated[:mid], rated[mid:]

    trends = []
    for metric in ("energy", "mood", "pain"):
        first_avg  = _avg([getattr(e, metric) for e in first_half])
        second_avg = _avg([getattr(e, metric) for e in second_half])
        delta = second_avg - first_avg

        # For pain, "improving" means going DOWN; for energy/mood, UP
        if metric == "pain":
            if delta <= -0.5:
                direction = "improving"
            elif delta >= 0.5:
                direction = "worsening"
            else:
                direction = "stable"
        else:
            if delta >= 0.5:
                direction = "improving"
            elif delta <= -0.5:
                direction = "worsening"
            else:
                direction = "stable"

        trends.append(Trend(
            metric          = metric,
            direction       = direction,
            first_half_avg  = first_avg,
            second_half_avg = second_avg,
        ))

    return trends


# ── Top symptoms across the period ────────────────────────────────────────────

def find_top_symptoms(entries: list[DailyEntry], top_n: int = 5) -> list[tuple]:
    counts: dict[str, int] = {}
    for e in entries:
        for s in e.symptoms:
            counts[s] = counts.get(s, 0) + 1
    return sorted(counts.items(), key=lambda x: x[1], reverse=True)[:top_n]


# ── Main report generator ─────────────────────────────────────────────────────

def generate_report(days: int = 14) -> InsightsReport:
    """
    Builds the full InsightsReport for the last `days` days.
    This is the single entry point eve.py calls.
    """
    entries = load_entries(days)

    if len(entries) < MIN_ENTRIES_FOR_REPORT:
        return InsightsReport(
            period_days       = days,
            entries_analysed  = len(entries),
            date_range        = _date_range_str(entries),
            has_enough_data   = False,
            notes = [
                f"Only {len(entries)} day(s) logged in the last {days} days. "
                f"Need at least {MIN_ENTRIES_FOR_REPORT} logged days for a meaningful report."
            ],
        )

    rated = [e for e in entries if e.is_complete()]

    report = InsightsReport(
        period_days       = days,
        entries_analysed  = len(entries),
        date_range        = _date_range_str(entries),
        has_enough_data   = True,
        avg_energy        = _avg([e.energy for e in rated]),
        avg_mood          = _avg([e.mood   for e in rated]),
        avg_pain          = _avg([e.pain   for e in rated]),
        avg_stress        = _avg([e.stress for e in rated]),
        trends             = find_trends(entries),
        habit_correlations = find_habit_correlations(entries),
        cycle_patterns      = find_cycle_patterns(entries),
        top_symptoms       = find_top_symptoms(entries),
    )

    return report


def _date_range_str(entries: list[DailyEntry]) -> str:
    if not entries:
        return "no entries"
    return f"{entries[0].date} to {entries[-1].date}"


# ── Plain-language text summary ───────────────────────────────────────────────

def build_text_summary(report: InsightsReport) -> str:
    """
    Converts the structured report into a plain-language summary.
    This is what gets shown to the user and injected into the LLM context.
    """
    if not report.has_enough_data:
        lines = [f"Weekly Insights ({report.date_range})", ""]
        lines.extend(report.notes)
        return "\n".join(lines)

    lines = []
    lines.append(f"Weekly Insights — {report.date_range}")
    lines.append(f"({report.entries_analysed} days logged)")
    lines.append("")
    lines.append(f"Averages: energy {report.avg_energy}/5, mood {report.avg_mood}/5, "
                 f"pain {report.avg_pain}/5, stress {report.avg_stress}/5")

    # ── Trends ────────────────────────────────────────────────────────────────
    notable_trends = [t for t in report.trends if t.direction != "stable"]
    if notable_trends:
        lines.append("")
        lines.append("Trends:")
        for t in notable_trends:
            arrow = "↑" if t.second_half_avg > t.first_half_avg else "↓"
            lines.append(
                f"  - {t.metric.capitalize()} is {t.direction} "
                f"({t.first_half_avg} → {t.second_half_avg} {arrow})"
            )

    # ── Cycle patterns ────────────────────────────────────────────────────────
    if report.cycle_patterns:
        lines.append("")
        lines.append("By cycle phase:")
        phase_labels = {
            "period": "During period",
            "early":  "Early cycle (days 1-7)",
            "mid":    "Mid cycle (days 8-18)",
            "late":   "Late cycle (days 19+)",
        }
        for p in sorted(report.cycle_patterns, key=lambda x: x.phase):
            label = phase_labels.get(p.phase, p.phase)
            syms  = ", ".join(p.top_symptoms) if p.top_symptoms else "none logged"
            lines.append(
                f"  - {label} ({p.day_count}d): energy {p.avg_energy}/5, "
                f"pain {p.avg_pain}/5 | common: {syms}"
            )

    # ── Habit correlations ────────────────────────────────────────────────────
    if report.habit_correlations:
        lines.append("")
        lines.append("Habits that coincide with different days:")
        for h in report.habit_correlations:
            parts = []
            if abs(h.energy_delta()) >= 0.5:
                sign = "higher" if h.energy_delta() > 0 else "lower"
                parts.append(f"energy {sign} by {abs(h.energy_delta())}")
            if abs(h.mood_delta()) >= 0.5:
                sign = "higher" if h.mood_delta() > 0 else "lower"
                parts.append(f"mood {sign} by {abs(h.mood_delta())}")
            if abs(h.pain_delta()) >= 0.5:
                sign = "lower" if h.pain_delta() < 0 else "higher"
                parts.append(f"pain {sign} by {abs(h.pain_delta())}")
            detail = ", ".join(parts)
            lines.append(f"  - On days with '{h.habit}' ({h.days_with}d vs {h.days_without}d without): {detail}")

    # ── Top symptoms ──────────────────────────────────────────────────────────
    if report.top_symptoms:
        lines.append("")
        lines.append("Most frequent symptoms:")
        for sym, count in report.top_symptoms:
            lines.append(f"  - {sym} ({count} days)")

    # ── Caveat ────────────────────────────────────────────────────────────────
    lines.append("")
    lines.append(
        "Note: these are observed patterns in your own logged data, not medical "
        "conclusions. Correlation isn't causation — short logging periods can "
        "show patterns that don't hold up over time."
    )

    return "\n".join(lines)


# ── CLI ──────────────────────────────────────────────────────────────────────

def print_report(days: int = 14):
    report = generate_report(days)
    print("\n" + "═"*60)
    print(report.to_text())
    print("═"*60 + "\n")


def parse_args():
    p = argparse.ArgumentParser(description="Weekly PCOS symptom insights")
    p.add_argument("--days", type=int, default=14, help="How many days to analyse (default 14)")
    p.add_argument("--json", action="store_true", help="Output raw JSON instead of text")
    return p.parse_args()


def main():
    args = parse_args()
    report = generate_report(args.days)

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print_report(args.days)


if __name__ == "__main__":
    main()

"""
ADDITION TO weekly_insights.py
--------------------------------
Add this function to the BOTTOM of your existing weekly_insights.py file.

The original generate_report() reads from symptom_log.json directly.
This new version accepts a list of DailyEntry objects already loaded
from PostgreSQL, so server.py can pass in per-user entries.
"""


def generate_report_from_entries(entries: list, days: int = 14) -> "InsightsReport":
    """
    Same as generate_report() but accepts a pre-loaded list of DailyEntry
    objects instead of reading from the JSON file.

    Used by server.py which pulls entries from PostgreSQL per user.

    Args:
        entries: list of DailyEntry objects, sorted oldest-first
        days:    the period these entries cover (used for display only)

    Returns:
        InsightsReport
    """
    if len(entries) < MIN_ENTRIES_FOR_REPORT:
        return InsightsReport(
            period_days      = days,
            entries_analysed = len(entries),
            date_range       = _date_range_str(entries),
            has_enough_data  = False,
            notes=[
                f"Only {len(entries)} day(s) logged in the last {days} days. "
                f"Need at least {MIN_ENTRIES_FOR_REPORT} logged days for a meaningful report."
            ],
        )

    rated = [e for e in entries if e.is_complete()]

    return InsightsReport(
        period_days        = days,
        entries_analysed   = len(entries),
        date_range         = _date_range_str(entries),
        has_enough_data    = True,
        avg_energy         = _avg([e.energy for e in rated]),
        avg_mood           = _avg([e.mood   for e in rated]),
        avg_pain           = _avg([e.pain   for e in rated]),
        avg_stress         = _avg([e.stress for e in rated]),
        trends             = find_trends(entries),
        habit_correlations = find_habit_correlations(entries),
        cycle_patterns     = find_cycle_patterns(entries),
        top_symptoms       = find_top_symptoms(entries),
    )