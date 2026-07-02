"""
subtype_drift.py
-----------------
Adaptive reclassification check for Eve.

Compares what the user is actually logging in symptom_tracker.py
against the subtype they were assigned by classify_subtype.py.
If their logged symptoms have consistently pointed to a different
subtype for long enough, nudge them to redo the intake questionnaire.

This does NOT auto-reclassify. The intake questionnaire captures
context a symptom log can't (test results, fertility concerns, severity
nuance) — so a drift signal is a *suggestion to re-check*, not an
automatic override.

Public API (used by eve.py):
    check_drift(profile, days=14) -> DriftResult
    DriftResult.should_nudge      -> bool
    DriftResult.to_message()      -> str (shown to user)
"""

from dataclasses import dataclass, field
from datetime import date, timedelta

from symptom_tracker import DailyEntry, get_recent, SYMPTOM_GROUPS

# ── Map symptom groups to PCOS subtypes ──────────────────────────────────────
# Mirrors the clinical domains in classify_subtype.py's question bank.

GROUP_TO_SUBTYPE = {
    "Skin & hair (HA)":   "HA",
    "Metabolic":           "OB_metabolic",
    "Cycle & hormonal":    "reproductive",
    "Wellbeing":           None,   # not subtype-specific, excluded from drift signal
}

# Flat lookup: symptom string → subtype it signals
SYMPTOM_TO_SUBTYPE = {
    symptom: GROUP_TO_SUBTYPE[group]
    for group, symptoms in SYMPTOM_GROUPS.items()
    for symptom in symptoms
    if GROUP_TO_SUBTYPE[group] is not None
}

# ── Thresholds ────────────────────────────────────────────────────────────────

MIN_DAYS_FOR_DRIFT_CHECK   = 10   # need at least this many logged days to check
MIN_SYMPTOM_DAYS           = 5    # need at least this many symptom-logging days
DRIFT_DOMINANCE_RATIO      = 0.55 # the alternate subtype must be >55% of signal
DRIFT_MIN_GAP              = 3    # alternate subtype's symptom-days must exceed
                                    # assigned subtype's by at least this many days

# Re-check cooldown — don't nag every single session
RECHECK_COOLDOWN_DAYS      = 7


@dataclass
class DriftResult:
    checked:           bool             = False
    should_nudge:      bool             = False
    assigned_subtype:  str              = ""
    suggested_subtype: str              = ""
    symptom_days_by_subtype: dict       = field(default_factory=dict)
    days_analysed:     int              = 0
    reason:            str              = ""

    def to_message(self) -> str:
        """Human-readable nudge message shown in the chat loop."""
        if not self.should_nudge:
            return ""

        from classify_subtype import SUBTYPE_INFO
        assigned_name  = SUBTYPE_INFO.get(self.assigned_subtype,  {}).get("name", self.assigned_subtype)
        suggested_name = SUBTYPE_INFO.get(self.suggested_subtype, {}).get("name", self.suggested_subtype)

        lines = [
            "📋 A pattern in your recent logs caught my attention.",
            "",
            f"You're currently classified as: {assigned_name}",
            f"But over the last {self.days_analysed} days, your logged symptoms have "
            f"leaned more toward: {suggested_name}",
            "",
            self.reason,
            "",
            "This doesn't mean your original answers were wrong — symptoms can shift, "
            "or daily experience doesn't always match a one-time questionnaire.",
            "",
            "Want to redo the intake questionnaire? Type 'reset profile' to do that now, "
            "or just keep going and I'll ask again later.",
        ]
        return "\n".join(lines)


def _count_symptom_days_by_subtype(entries: list[DailyEntry]) -> dict[str, int]:
    """
    For each subtype, counts how many distinct days had at least one
    symptom from that subtype's group logged.

    A day with both an HA symptom and a metabolic symptom counts toward both —
    we're measuring presence of signal, not exclusivity.
    """
    counts = {"HA": 0, "OB_metabolic": 0, "reproductive": 0}

    for e in entries:
        subtypes_today = set()
        for symptom in e.symptoms:
            subtype = SYMPTOM_TO_SUBTYPE.get(symptom)
            if subtype:
                subtypes_today.add(subtype)
        for s in subtypes_today:
            counts[s] += 1

    return counts


def check_drift(profile, days: int = 14) -> DriftResult:
    """
    Main entry point. Compares logged symptom patterns to the assigned subtype.

    Returns a DriftResult. should_nudge=True only when:
      - Enough days have been logged (MIN_DAYS_FOR_DRIFT_CHECK)
      - Enough of those days had symptoms logged at all (MIN_SYMPTOM_DAYS)
      - One alternate subtype clearly dominates the signal
        (both a ratio threshold AND an absolute-gap threshold, so a
         single noisy day can't trigger a nudge)
      - The assigned subtype is a real PCOS subtype (not general/unlikely_pcos —
        those already have no filter, so there's nothing to "drift" from)
    """
    assigned = profile.subtype

    # Nothing to drift from if not currently on a specific subtype
    if assigned not in ("HA", "OB_metabolic", "reproductive"):
        return DriftResult(checked=False, reason="No specific subtype assigned to check against.")

    raw     = get_recent(days)
    entries = [DailyEntry.from_dict(r) for r in raw]

    if len(entries) < MIN_DAYS_FOR_DRIFT_CHECK:
        return DriftResult(
            checked=False,
            assigned_subtype=assigned,
            days_analysed=len(entries),
            reason=f"Only {len(entries)} days logged — need {MIN_DAYS_FOR_DRIFT_CHECK}+ for a drift check.",
        )

    symptom_days = sum(1 for e in entries if e.symptoms)
    if symptom_days < MIN_SYMPTOM_DAYS:
        return DriftResult(
            checked=True,
            should_nudge=False,
            assigned_subtype=assigned,
            days_analysed=len(entries),
            reason=f"Only {symptom_days} days had symptoms logged — not enough signal to compare.",
        )

    counts = _count_symptom_days_by_subtype(entries)
    total_signal = sum(counts.values())

    if total_signal == 0:
        return DriftResult(
            checked=True, should_nudge=False, assigned_subtype=assigned,
            days_analysed=len(entries), symptom_days_by_subtype=counts,
            reason="No subtype-specific symptoms logged in this period.",
        )

    # Find the dominant subtype in the logged data
    ranked = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    top_subtype, top_count = ranked[0]
    assigned_count = counts.get(assigned, 0)

    ratio = top_count / total_signal

    # No drift if the assigned subtype IS the dominant one
    if top_subtype == assigned:
        return DriftResult(
            checked=True, should_nudge=False, assigned_subtype=assigned,
            days_analysed=len(entries), symptom_days_by_subtype=counts,
            reason="Logged symptoms still align with your assigned subtype.",
        )

    # Drift only flagged if BOTH thresholds are met:
    # the alternate subtype must dominate the ratio AND exceed by an absolute gap
    gap = top_count - assigned_count
    if ratio >= DRIFT_DOMINANCE_RATIO and gap >= DRIFT_MIN_GAP:
        from classify_subtype import SUBTYPE_INFO
        reason = (
            f"Symptoms linked to {SUBTYPE_INFO[top_subtype]['name']} appeared on "
            f"{top_count} of {symptom_days} symptom-logging days, versus "
            f"{assigned_count} days for your assigned subtype."
        )
        return DriftResult(
            checked=True, should_nudge=True,
            assigned_subtype=assigned, suggested_subtype=top_subtype,
            days_analysed=len(entries), symptom_days_by_subtype=counts,
            reason=reason,
        )

    return DriftResult(
        checked=True, should_nudge=False, assigned_subtype=assigned,
        days_analysed=len(entries), symptom_days_by_subtype=counts,
        reason="Some variation in logged symptoms, but not enough to suggest a different subtype.",
    )


# ── Cooldown tracking (avoid nagging every session) ───────────────────────────
# Stored inside the user_profile.json itself via two extra fields the caller
# can set: profile.last_drift_check (ISO date string).
# Kept here as a pure helper so classify_subtype.py doesn't need to import this module.

def should_run_check(last_check_iso: str | None) -> bool:
    """
    Returns True if enough time has passed since the last drift check
    to run another one (avoids nudging every single session).
    """
    if not last_check_iso:
        return True
    try:
        last_check = date.fromisoformat(last_check_iso[:10])
    except ValueError:
        return True
    return (date.today() - last_check) >= timedelta(days=RECHECK_COOLDOWN_DAYS)


# ── CLI for standalone testing ────────────────────────────────────────────────

if __name__ == "__main__":
    from classify_subtype import load_profile

    profile = load_profile()
    if not profile:
        print("No profile found. Run classify_subtype.py first.")
    else:
        result = check_drift(profile, days=14)
        print(f"\nChecked: {result.checked}")
        print(f"Should nudge: {result.should_nudge}")
        print(f"Reason: {result.reason}")
        if result.should_nudge:
            print(f"\n{result.to_message()}")

"""
ADDITION TO subtype_drift.py
------------------------------
Add this function to the BOTTOM of your existing subtype_drift.py file.

The original check_drift() calls get_recent() which reads symptom_log.json.
This new version accepts a pre-loaded list of DailyEntry objects from
PostgreSQL so server.py can pass in per-user entries directly.
"""


def check_drift_from_entries(profile, entries: list, days: int = 14) -> "DriftResult":
    """
    Same as check_drift() but accepts a pre-loaded list of DailyEntry
    objects instead of reading from the JSON file.

    Used by server.py which pulls entries from PostgreSQL per user.

    Args:
        profile: any object with a .subtype attribute
        entries: list of DailyEntry objects
        days:    the period these entries cover (used for display only)

    Returns:
        DriftResult
    """
    assigned = profile.subtype

    # Nothing to drift from if not on a specific subtype
    if assigned not in ("HA", "OB_metabolic", "reproductive"):
        return DriftResult(
            checked=False,
            reason="No specific subtype assigned to check against."
        )

    if len(entries) < MIN_DAYS_FOR_DRIFT_CHECK:
        return DriftResult(
            checked          = False,
            assigned_subtype = assigned,
            days_analysed    = len(entries),
            reason=(
                f"Only {len(entries)} days logged — "
                f"need {MIN_DAYS_FOR_DRIFT_CHECK}+ for a drift check."
            ),
        )

    symptom_days = sum(1 for e in entries if e.symptoms)
    if symptom_days < MIN_SYMPTOM_DAYS:
        return DriftResult(
            checked          = True,
            should_nudge     = False,
            assigned_subtype = assigned,
            days_analysed    = len(entries),
            reason=(
                f"Only {symptom_days} days had symptoms logged "
                f"— not enough signal to compare."
            ),
        )

    counts       = _count_symptom_days_by_subtype(entries)
    total_signal = sum(counts.values())

    if total_signal == 0:
        return DriftResult(
            checked                  = True,
            should_nudge             = False,
            assigned_subtype         = assigned,
            days_analysed            = len(entries),
            symptom_days_by_subtype  = counts,
            reason="No subtype-specific symptoms logged in this period.",
        )

    ranked               = sorted(counts.items(), key=lambda x: x[1], reverse=True)
    top_subtype, top_count = ranked[0]
    assigned_count       = counts.get(assigned, 0)
    ratio                = top_count / total_signal

    if top_subtype == assigned:
        return DriftResult(
            checked                  = True,
            should_nudge             = False,
            assigned_subtype         = assigned,
            days_analysed            = len(entries),
            symptom_days_by_subtype  = counts,
            reason="Logged symptoms still align with your assigned subtype.",
        )

    gap = top_count - assigned_count
    if ratio >= DRIFT_DOMINANCE_RATIO and gap >= DRIFT_MIN_GAP:
        from classify_subtype import SUBTYPE_INFO
        reason = (
            f"Symptoms linked to {SUBTYPE_INFO[top_subtype]['name']} appeared on "
            f"{top_count} of {symptom_days} symptom-logging days, versus "
            f"{assigned_count} days for your assigned subtype."
        )
        return DriftResult(
            checked                  = True,
            should_nudge             = True,
            assigned_subtype         = assigned,
            suggested_subtype        = top_subtype,
            days_analysed            = len(entries),
            symptom_days_by_subtype  = counts,
            reason                   = reason,
        )

    return DriftResult(
        checked                  = True,
        should_nudge             = False,
        assigned_subtype         = assigned,
        days_analysed            = len(entries),
        symptom_days_by_subtype  = counts,
        reason=(
            "Some variation in logged symptoms, but not enough "
            "to suggest a different subtype."
        ),
    )