"""
symptom_tracker.py
------------------
Daily symptom, cycle, mood, and energy logger for the PCOS app.

Saves everything locally to symptom_log.json — no cloud, no accounts.
Designed to be called from eve.py but also works standalone.

Usage:
    python symptom_tracker.py              # log today's entry
    python symptom_tracker.py --summary    # print last 7 days
    python symptom_tracker.py --history 14 # print last 14 days
    python symptom_tracker.py --export     # export to symptom_log.csv

Public API (used by eve.py):
    log_today()                   → interactive logging session
    get_recent(n)                 → list of last n DailyEntry dicts
    build_context_snippet(n)      → short string injected into LLM prompt
    already_logged_today()        → bool — avoid double-logging
"""

import json
import os
import sys
import csv
import argparse
from datetime import date, datetime, timedelta
from dataclasses import dataclass, field, asdict
from textwrap import dedent

LOG_FILE = "symptom_log.json"

# ── Symptom vocabulary ────────────────────────────────────────────────────────
# Grouped by PCOS domain so the summary is easy to read at a glance.
# Each group maps to a subtype — used later to detect if symptoms are shifting.

SYMPTOM_GROUPS = {
    "Skin & hair (HA)": [
        "acne",
        "oily skin",
        "facial hair",
        "scalp hair loss",
    ],
    "Metabolic": [
        "bloating",
        "sugar cravings",
        "brain fog",
        "weight change",
    ],
    "Cycle & hormonal": [
        "cramps",
        "spotting",
        "breast tenderness",
        "hot flashes",
    ],
    "Wellbeing": [
        "headache",
        "nausea",
        "joint pain",
        "sleep problems",
    ],
}

# Flat list for easy lookup
ALL_SYMPTOMS = [s for group in SYMPTOM_GROUPS.values() for s in group]

# ── DailyEntry dataclass ──────────────────────────────────────────────────────

@dataclass
class DailyEntry:
    date:           str           # ISO format: "2026-06-01"

    # ── Cycle ─────────────────────────────────────────────────────────────────
    cycle_day:      int   = 0     # day of cycle (1 = first day of period, 0 = unknown)
    period:         bool  = False # currently menstruating?
    period_flow:    str   = ""    # light / medium / heavy / none

    # ── Rated 1–5 scales ──────────────────────────────────────────────────────
    energy:         int   = 0     # 1 (exhausted) → 5 (great)
    mood:           int   = 0     # 1 (very low)  → 5 (great)
    stress:         int   = 0     # 1 (none)       → 5 (severe)
    pain:           int   = 0     # 1 (none)       → 5 (severe)
    sleep_quality:  int   = 0     # 1 (terrible)   → 5 (excellent)
    sleep_hours:    float = 0.0   # hours slept

    # ── Symptoms present today ────────────────────────────────────────────────
    symptoms:       list  = field(default_factory=list)   # subset of ALL_SYMPTOMS

    # ── Lifestyle ─────────────────────────────────────────────────────────────
    exercise:       str   = ""    # none / light / moderate / intense
    diet_notes:     str   = ""    # free text, e.g. "low-GI day", "ate lots of sugar"
    water_litres:   float = 0.0
    supplements:    str   = ""    # free text, e.g. "inositol 2g, vitamin D"
    medications:    str   = ""    # free text

    # ── Free notes ────────────────────────────────────────────────────────────
    notes:          str   = ""

    # ── Metadata ──────────────────────────────────────────────────────────────
    logged_at:      str   = ""    # ISO datetime when entry was created

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "DailyEntry":
        valid = {k: v for k, v in d.items() if k in DailyEntry.__dataclass_fields__}
        return DailyEntry(**valid)

    def is_complete(self) -> bool:
        """True if at least energy, mood, and stress were rated."""
        return self.energy > 0 and self.mood > 0 and self.stress > 0


# ── Load / save log ───────────────────────────────────────────────────────────

def load_log() -> dict[str, dict]:
    """Returns {date_str: entry_dict}. Creates file if missing."""
    if not os.path.exists(LOG_FILE):
        return {}
    with open(LOG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_log(log: dict[str, dict]):
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2, ensure_ascii=False)


def already_logged_today() -> bool:
    log = load_log()
    return date.today().isoformat() in log


def get_entry(date_str: str) -> DailyEntry | None:
    log = load_log()
    raw = log.get(date_str)
    return DailyEntry.from_dict(raw) if raw else None


def save_entry(entry: DailyEntry):
    log = load_log()
    log[entry.date] = entry.to_dict()
    save_log(log)


# ── Input helpers ─────────────────────────────────────────────────────────────

def ask_scale(prompt: str, low_label: str, high_label: str, allow_skip: bool = True) -> int:
    """Asks for a 1–5 rating. Returns 0 if skipped."""
    full_prompt = f"\n  {prompt}\n  [{low_label}] 1  2  3  4  5 [{high_label}]"
    if allow_skip:
        full_prompt += "  (Enter to skip)"
    full_prompt += "\n  → "

    while True:
        raw = input(full_prompt).strip()
        if not raw and allow_skip:
            return 0
        if raw in ("1", "2", "3", "4", "5"):
            return int(raw)
        print("  Please enter 1–5 or press Enter to skip.")


def ask_choice(prompt: str, options: list[str], allow_skip: bool = True) -> str:
    """Numbered multiple-choice. Returns chosen string or '' if skipped."""
    print(f"\n  {prompt}")
    for i, opt in enumerate(options, 1):
        print(f"    {i}. {opt}")
    if allow_skip:
        print("    Enter to skip")

    while True:
        raw = input("  → ").strip()
        if not raw and allow_skip:
            return ""
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(options):
                return options[idx]
        except ValueError:
            pass
        print(f"  Please enter 1–{len(options)} or press Enter to skip.")


def ask_yes_no(prompt: str) -> bool:
    while True:
        raw = input(f"\n  {prompt} (y/n): ").strip().lower()
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no", ""):
            return False
        print("  Please enter y or n.")


def ask_symptoms() -> list[str]:
    """
    Shows symptoms grouped by domain. User enters comma-separated numbers.
    Returns list of symptom strings present today.
    """
    print("\n  Which symptoms are you experiencing today?")
    print("  Enter the numbers, comma-separated. Press Enter if none.\n")

    numbered = []
    idx = 1
    for group_name, symptoms in SYMPTOM_GROUPS.items():
        print(f"  {group_name}")
        for s in symptoms:
            print(f"    {idx:2d}. {s}")
            numbered.append(s)
            idx += 1

    raw = input("\n  → ").strip()
    if not raw:
        return []

    chosen = []
    for part in raw.split(","):
        part = part.strip()
        try:
            i = int(part) - 1
            if 0 <= i < len(numbered):
                chosen.append(numbered[i])
        except ValueError:
            pass

    return chosen


def ask_float(prompt: str, allow_skip: bool = True) -> float:
    suffix = " (Enter to skip)" if allow_skip else ""
    while True:
        raw = input(f"\n  {prompt}{suffix}\n  → ").strip()
        if not raw and allow_skip:
            return 0.0
        try:
            val = float(raw)
            if val >= 0:
                return val
        except ValueError:
            pass
        print("  Please enter a number.")


# ── Interactive logging session ───────────────────────────────────────────────

def log_today(force: bool = False) -> DailyEntry:
    """
    Runs the full interactive logging session for today.
    If already logged today and force=False, asks whether to overwrite.
    Returns the completed DailyEntry.
    """
    today     = date.today().isoformat()
    existing  = get_entry(today)

    if existing and not force:
        print(f"\n  You've already logged today ({today}).")
        overwrite = ask_yes_no("Overwrite today's entry?")
        if not overwrite:
            print("  Keeping existing entry.")
            return existing

    print("\n" + "═"*52)
    print("  Eve — Daily Log")
    print(f"  {today}")
    print("═"*52)
    print("\n  This takes about 2 minutes. Press Enter to skip any question.\n")

    entry = DailyEntry(date=today, logged_at=datetime.now().isoformat())

    # ── Section 1: Cycle ──────────────────────────────────────────────────────
    print("  ── Cycle ─────────────────────────────────────────")
    entry.period = ask_yes_no("Is your period today?")
    if entry.period:
        entry.period_flow = ask_choice(
            "Flow level:",
            ["light", "medium", "heavy"],
        )
        entry.cycle_day = 1  # assume day 1 if they don't know

    raw_cd = input("\n  Cycle day number (e.g. 14) — Enter to skip\n  → ").strip()
    if raw_cd.isdigit():
        entry.cycle_day = int(raw_cd)

    # ── Section 2: How you feel ───────────────────────────────────────────────
    print("\n  ── How you feel today ─────────────────────────────")
    entry.energy       = ask_scale("Energy",       "exhausted", "great")
    entry.mood         = ask_scale("Mood",          "very low",  "great")
    entry.stress       = ask_scale("Stress",        "none",      "severe")
    entry.pain         = ask_scale("Pain / cramps", "none",      "severe")
    entry.sleep_quality= ask_scale("Sleep quality", "terrible",  "excellent")
    entry.sleep_hours  = ask_float("Hours of sleep last night?")

    # ── Section 3: Symptoms ───────────────────────────────────────────────────
    print("\n  ── Symptoms ───────────────────────────────────────")
    entry.symptoms = ask_symptoms()

    # ── Section 4: Lifestyle ─────────────────────────────────────────────────
    print("\n  ── Lifestyle ──────────────────────────────────────")
    entry.exercise = ask_choice(
        "Exercise today:",
        ["none", "light (walk/yoga)", "moderate (30+ min)", "intense (gym/run)"],
    )
    entry.water_litres  = ask_float("Water intake (litres)?")
    entry.supplements   = input("\n  Supplements taken today? (Enter to skip)\n  → ").strip()
    entry.medications   = input("\n  Medications today? (Enter to skip)\n  → ").strip()
    entry.diet_notes    = input("\n  Diet notes? (e.g. 'low-GI', 'lots of sugar') (Enter to skip)\n  → ").strip()
    entry.notes         = input("\n  Anything else to note? (Enter to skip)\n  → ").strip()

    # ── Save ──────────────────────────────────────────────────────────────────
    save_entry(entry)
    print(f"\n  ✓ Entry saved for {today}")
    return entry


# ── Retrieve recent entries ───────────────────────────────────────────────────

def get_recent(n: int = 7) -> list[dict]:
    """
    Returns the last n entries as dicts, sorted newest-first.
    Used by eve.py to inject context into the LLM prompt.
    """
    log = load_log()
    sorted_dates = sorted(log.keys(), reverse=True)
    return [log[d] for d in sorted_dates[:n]]


def build_context_snippet(n: int = 3) -> str:
    """
    Builds a compact, human-readable summary of the last n days.
    Injected into the LLM system prompt so it can personalise advice.

    Example output:
        Recent symptom log (last 3 days):
        2026-06-01: energy 3/5, mood 4/5, pain 2/5 | symptoms: acne, bloating | period: no
        2026-05-31: energy 2/5, mood 2/5, pain 4/5 | symptoms: cramps, brain fog | period: yes (heavy)
        2026-05-30: energy 4/5, mood 4/5, pain 1/5 | symptoms: none | period: no
    """
    recent = get_recent(n)
    if not recent:
        return "No symptom history logged yet."

    lines = [f"Recent symptom log (last {len(recent)} days):"]
    for raw in recent:
        e = DailyEntry.from_dict(raw)

        ratings = f"energy {e.energy}/5, mood {e.mood}/5, pain {e.pain}/5"

        syms = ", ".join(e.symptoms) if e.symptoms else "none"

        if e.period:
            period_str = f"period: yes ({e.period_flow})" if e.period_flow else "period: yes"
        else:
            period_str = "period: no"

        extras = []
        if e.diet_notes:
            extras.append(f"diet: {e.diet_notes}")
        if e.supplements:
            extras.append(f"supps: {e.supplements}")

        line = f"{e.date}: {ratings} | symptoms: {syms} | {period_str}"
        if extras:
            line += " | " + ", ".join(extras)
        lines.append(line)

    return "\n".join(lines)


# ── Summary display ───────────────────────────────────────────────────────────

def print_summary(days: int = 7):
    """Prints a readable summary table of recent entries."""
    recent = get_recent(days)

    if not recent:
        print(f"\n  No entries found in {LOG_FILE}.")
        print("  Run:  python symptom_tracker.py  to log today.\n")
        return

    print(f"\n{'═'*68}")
    print(f"  Eve — Symptom Summary  (last {len(recent)} days)")
    print(f"{'═'*68}")
    print(f"  {'Date':<12} {'E':>2} {'M':>2} {'S':>2} {'P':>2} {'Sleep':>6}  Symptoms")
    print(f"  {'─'*12} {'─'*2} {'─'*2} {'─'*2} {'─'*2} {'─'*6}  {'─'*28}")

    for raw in recent:
        e = DailyEntry.from_dict(raw)
        e_s  = str(e.energy)      if e.energy      else "–"
        m_s  = str(e.mood)        if e.mood        else "–"
        st_s = str(e.stress)      if e.stress      else "–"
        p_s  = str(e.pain)        if e.pain        else "–"
        sl_s = f"{e.sleep_hours}h" if e.sleep_hours else "–"
        syms = ", ".join(e.symptoms[:3])
        if len(e.symptoms) > 3:
            syms += f" +{len(e.symptoms)-3}"
        period_marker = " 🔴" if e.period else ""

        print(f"  {e.date:<12} {e_s:>2} {m_s:>2} {st_s:>2} {p_s:>2} {sl_s:>6}  {syms}{period_marker}")

    print(f"\n  Key: E=Energy  M=Mood  S=Stress  P=Pain  (all 1–5)\n")

    # ── Averages ──────────────────────────────────────────────────────────────
    entries   = [DailyEntry.from_dict(r) for r in recent]
    rated     = [e for e in entries if e.is_complete()]

    if rated:
        avg_e  = sum(e.energy for e in rated) / len(rated)
        avg_m  = sum(e.mood   for e in rated) / len(rated)
        avg_p  = sum(e.pain   for e in rated) / len(rated)
        print(f"  Averages ({len(rated)} complete entries):")
        print(f"    Energy {avg_e:.1f}  Mood {avg_m:.1f}  Pain {avg_p:.1f}")

    # ── Top symptoms ──────────────────────────────────────────────────────────
    sym_counts: dict[str, int] = {}
    for e in entries:
        for s in e.symptoms:
            sym_counts[s] = sym_counts.get(s, 0) + 1

    if sym_counts:
        top = sorted(sym_counts.items(), key=lambda x: x[1], reverse=True)[:5]
        print(f"\n  Most frequent symptoms:")
        for sym, count in top:
            bar = "█" * count
            print(f"    {sym:<22} {bar}  ({count}d)")

    print()


# ── CSV export ────────────────────────────────────────────────────────────────

def export_csv():
    log = load_log()
    if not log:
        print("No entries to export.")
        return

    filename = f"symptom_export_{date.today().isoformat()}.csv"
    fields = list(DailyEntry.__dataclass_fields__.keys())

    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        for d in sorted(log.keys()):
            row = log[d].copy()
            # symptoms list → comma-separated string for CSV
            row["symptoms"] = "; ".join(row.get("symptoms", []))
            writer.writerow({k: row.get(k, "") for k in fields})

    print(f"  ✓ Exported {len(log)} entries to {filename}")


# ── Main ─────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="PCOS daily symptom tracker")
    p.add_argument("--summary",  action="store_true",      help="Show last 7 days")
    p.add_argument("--history",  type=int, metavar="DAYS", help="Show last N days")
    p.add_argument("--export",   action="store_true",      help="Export to CSV")
    p.add_argument("--force",    action="store_true",      help="Overwrite today if already logged")
    p.add_argument("--context",  action="store_true",      help="Print LLM context snippet")
    return p.parse_args()


def main():
    args = parse_args()

    if args.summary:
        print_summary(7)
        return

    if args.history:
        print_summary(args.history)
        return

    if args.export:
        export_csv()
        return

    if args.context:
        print(build_context_snippet(3))
        return

    # Default: log today
    log_today(force=args.force)
    print_summary(7)


if __name__ == "__main__":
    main()