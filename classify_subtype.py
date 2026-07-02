"""
classify_subtype.py
-------------------
PCOS subtype intake questionnaire + classifier.

Asks ~15 clinically-grounded questions, scores answers across four
subtype dimensions, and returns the most likely PCOS subtype.

Subtypes (based on Nature Medicine 2024 + clinical literature):
  HA           — Hyperandrogenic  (high androgens, acne, hirsutism)
  OB_metabolic — Metabolic        (insulin resistance, weight, fatigue)
  reproductive — Reproductive     (irregular cycles, fertility, high LH/AMH)
  general      — Mixed/unclear    (symptoms spread across subtypes)

Usage:
  python classify_subtype.py           # run intake, save profile
  python classify_subtype.py --show    # print saved profile
  python classify_subtype.py --reset   # delete profile, re-run intake

Output:
  user_profile.json  — saved subtype + symptom scores + raw answers
"""

import json
import os
import sys
import argparse
from dataclasses import dataclass, field, asdict
from datetime import datetime
from textwrap import dedent

PROFILE_FILE = "user_profile.json"

# ── Subtype labels + descriptions shown to the user ──────────────────────────

SUBTYPE_INFO = {
    "HA": {
        "name":    "Hyperandrogenic PCOS",
        "summary": "Your symptoms suggest elevated androgens (male hormones) as the primary driver.",
        "common":  "Acne, excess facial/body hair, hair thinning, oily skin.",
        "focus":   "Anti-androgen strategies, spearmint, low-GI diet, liver support.",
    },
    "OB_metabolic": {
        "name":    "Metabolic PCOS",
        "summary": "Your symptoms suggest insulin resistance and metabolic dysfunction as the primary driver.",
        "common":  "Weight gain, fatigue, sugar cravings, brain fog, dark skin patches.",
        "focus":   "Insulin sensitivity, inositol, metformin (if prescribed), low-GI diet, exercise.",
    },
    "reproductive": {
        "name":    "Reproductive PCOS",
        "summary": "Your symptoms suggest reproductive hormone imbalance (LH/AMH) as the primary driver.",
        "common":  "Very irregular or absent periods, difficulty conceiving, mild/no metabolic symptoms.",
        "focus":   "Cycle regulation, ovulation support, inositol, stress reduction.",
    },
    "general": {
        "name":    "Mixed / General PCOS",
        "summary": "Your symptoms are spread across multiple PCOS subtypes.",
        "common":  "A combination of hormonal, metabolic, and reproductive symptoms.",
        "focus":   "Broad lifestyle approach: anti-inflammatory diet, stress management, regular movement.",
    },
    "unlikely_pcos": {
        "name":    "PCOS unlikely based on your answers",
        "summary": "Your answers don't show enough PCOS indicators for a confident classification.",
        "common":  "Few or no reported symptoms across the key PCOS domains.",
        "focus":   (
            "Eve can still answer general questions about hormonal health. "
            "If you do have a PCOS diagnosis from a doctor, run --reset and "
            "answer based on your diagnosed symptoms rather than current experience."
        ),
    },
}

# ── Question bank ─────────────────────────────────────────────────────────────
#
# Each question has:
#   id         — unique key
#   text       — what the user sees
#   options    — list of (display_text, scores_dict) tuples
#                scores_dict maps subtype → points awarded for that answer
#   required   — if True, skip logic won't bypass this question
#
# Scoring philosophy:
#   Each answer adds points to one or more subtype buckets.
#   The subtype with the highest total score wins.
#   Questions worth more points are stronger diagnostic signals.

QUESTIONS = [

    # ── Section 1: Cycle & reproductive ──────────────────────────────────────
    {
        "id":   "cycle_regularity",
        "text": "How regular are your menstrual cycles?",
        "options": [
            ("Very regular (every 25–35 days)",         {"reproductive": 0, "HA": 0, "OB_metabolic": 0}),
            ("Slightly irregular (36–45 days apart)",   {"reproductive": 2, "HA": 1, "OB_metabolic": 1}),
            ("Very irregular (45+ days or unpredictable)", {"reproductive": 3, "HA": 2, "OB_metabolic": 2}),
            ("Absent for 3+ months at a time",          {"reproductive": 4, "HA": 2, "OB_metabolic": 2}),
        ],
    },
    {
        "id":   "fertility_concern",
        "text": "Have you had difficulty getting pregnant, or are you concerned about fertility?",
        "options": [
            ("Not trying / not concerned",   {"reproductive": 0}),
            ("Somewhat concerned",           {"reproductive": 2}),
            ("Yes, actively struggling",     {"reproductive": 4}),
        ],
    },
    {
        "id":   "lh_amh",
        "text": "Have you had any hormone blood tests? If so, were LH or AMH flagged as high?",
        "options": [
            ("Not tested / don't know",      {"reproductive": 0}),
            ("Tested, results were normal",  {"reproductive": 0}),
            ("LH was high",                  {"reproductive": 3}),
            ("AMH was high",                 {"reproductive": 3}),
            ("Both LH and AMH were high",    {"reproductive": 5}),
        ],
    },

    # ── Section 2: Androgen / skin / hair ────────────────────────────────────
    {
        "id":   "acne",
        "text": "Do you experience acne, particularly on your jawline, chin, or back?",
        "options": [
            ("No acne",                      {"HA": 0}),
            ("Mild, occasional",             {"HA": 1}),
            ("Moderate, persistent",         {"HA": 3}),
            ("Severe / cystic acne",         {"HA": 5}),
        ],
    },
    {
        "id":   "hirsutism",
        "text": "Do you have excess facial or body hair (e.g. chin, upper lip, chest, stomach)?",
        "options": [
            ("No",                           {"HA": 0}),
            ("A little, not bothersome",     {"HA": 2}),
            ("Yes, noticeable",              {"HA": 4}),
            ("Yes, significant",             {"HA": 5}),
        ],
    },
    {
        "id":   "hair_loss",
        "text": "Have you noticed thinning hair or hair loss on your scalp (androgenic alopecia)?",
        "options": [
            ("No",                           {"HA": 0}),
            ("Mild thinning",                {"HA": 2}),
            ("Noticeable hair loss",         {"HA": 4}),
        ],
    },
    {
        "id":   "oily_skin",
        "text": "Is your skin noticeably oily?",
        "options": [
            ("No",                           {"HA": 0}),
            ("Somewhat",                     {"HA": 1}),
            ("Yes, significantly oily",      {"HA": 2}),
        ],
    },
    {
        "id":   "testosterone",
        "text": "Have you been told your testosterone or DHEAS levels are elevated?",
        "options": [
            ("Not tested / don't know",      {"HA": 0}),
            ("Tested, normal",               {"HA": 0}),
            ("Mildly elevated",              {"HA": 3}),
            ("Significantly elevated",       {"HA": 5}),
        ],
    },

    # ── Section 3: Metabolic / insulin resistance ─────────────────────────────
    {
        "id":   "weight_gain",
        "text": "Have you experienced unexplained weight gain, or do you find it very hard to lose weight?",
        "options": [
            ("No",                                      {"OB_metabolic": 0}),
            ("Mild difficulty losing weight",           {"OB_metabolic": 2}),
            ("Significant unexplained weight gain",     {"OB_metabolic": 4}),
            ("Rapid or persistent weight gain despite effort", {"OB_metabolic": 5}),
        ],
    },
    {
        "id":   "sugar_cravings",
        "text": "Do you experience intense sugar or carbohydrate cravings, especially after meals?",
        "options": [
            ("Rarely",           {"OB_metabolic": 0}),
            ("Sometimes",        {"OB_metabolic": 2}),
            ("Often",            {"OB_metabolic": 3}),
            ("Almost always",    {"OB_metabolic": 4}),
        ],
    },
    {
        "id":   "energy_fatigue",
        "text": "How would you describe your energy levels?",
        "options": [
            ("Generally good",                          {"OB_metabolic": 0}),
            ("Tired in the afternoons",                 {"OB_metabolic": 1}),
            ("Frequently fatigued",                     {"OB_metabolic": 3}),
            ("Chronic fatigue, brain fog most days",    {"OB_metabolic": 4}),
        ],
    },
    {
        "id":   "dark_patches",
        "text": "Do you have dark, velvety skin patches on your neck, underarms, or groin (acanthosis nigricans)?",
        "options": [
            ("No",               {"OB_metabolic": 0}),
            ("Maybe / unsure",   {"OB_metabolic": 2}),
            ("Yes",              {"OB_metabolic": 5}),
        ],
    },
    {
        "id":   "insulin_test",
        "text": "Have you been tested for insulin resistance or pre-diabetes?",
        "options": [
            ("Not tested",                      {"OB_metabolic": 0}),
            ("Tested, normal",                  {"OB_metabolic": 0}),
            ("Borderline / pre-diabetic",       {"OB_metabolic": 4}),
            ("Insulin resistant confirmed",     {"OB_metabolic": 6}),
        ],
    },

    # ── Section 4: Overlap / general signals ─────────────────────────────────
    {
        "id":   "bmi",
        "text": "How would you describe your body weight?",
        "options": [
            ("Underweight or average weight",   {"reproductive": 1, "HA": 1}),
            ("Slightly above average",          {"OB_metabolic": 1}),
            ("Overweight",                      {"OB_metabolic": 3}),
            ("Obese / significantly overweight",{"OB_metabolic": 4}),
        ],
    },
    {
        "id":   "mood",
        "text": "Do you experience mood swings, anxiety, or depression alongside your other symptoms?",
        "options": [
            ("Rarely",       {"general": 0}),
            ("Sometimes",    {"general": 1}),
            ("Often",        {"general": 2}),
            ("Severely",     {"general": 3}),
        ],
    },
]

# ── Dataclass for a user profile ─────────────────────────────────────────────

@dataclass
class UserProfile:
    subtype:       str   = "general"
    scores:        dict  = field(default_factory=dict)
    raw_answers:   dict  = field(default_factory=dict)
    name:          str   = ""
    created_at:    str   = ""
    updated_at:    str   = ""
    # min_year filter passed to retriever (prefer recent papers)
    min_year:      int   = 2018
    # Tracks last time subtype_drift.py ran a check — avoids nagging every session
    last_drift_check: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "UserProfile":
        return UserProfile(**{k: v for k, v in d.items() if k in UserProfile.__dataclass_fields__})


# ── Scoring engine ────────────────────────────────────────────────────────────

def score_answers(raw_answers: dict) -> dict:
    """
    Tallies points per subtype from raw_answers.
    raw_answers = {question_id: option_index}
    Returns {subtype: total_score}
    """
    totals = {"HA": 0, "OB_metabolic": 0, "reproductive": 0, "general": 0}

    for q in QUESTIONS:
        qid = q["id"]
        if qid not in raw_answers:
            continue
        idx = raw_answers[qid]
        _, score_map = q["options"][idx]
        for subtype, points in score_map.items():
            totals[subtype] += points

    return totals


def classify(scores: dict) -> str:
    """
    Returns the winning subtype, or 'unlikely_pcos' if evidence is too thin.

    Rules applied in order:
      1. Total score < MIN_TOTAL_SCORE → 'unlikely_pcos'
         Threshold of 6 ≈ "at least 2 moderate symptoms". Below this
         there isn't enough signal to assign any PCOS subtype confidently.
      2. Top two subtypes within 5 points → 'general' (mixed presentation)
      3. Otherwise → highest scorer wins
    """
    MIN_TOTAL_SCORE = 6

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    top, second = ranked[0], ranked[1]

    # Rule 1: not enough total evidence for any PCOS subtype
    if sum(scores.values()) < MIN_TOTAL_SCORE:
        return "unlikely_pcos"

    # Rule 2: mixed presentation
    if abs(top[1] - second[1]) <= 5:
        return "general"

    # Rule 3: clear winner
    return top[0]


# ── CLI: intake questionnaire ─────────────────────────────────────────────────

def ask_question(q: dict, q_num: int, total: int) -> int:
    """
    Displays one question and returns the index of the chosen option.
    Handles invalid input gracefully.
    """
    print(f"\n{'─'*52}")
    print(f"  Question {q_num}/{total}")
    print(f"\n  {q['text']}\n")

    for i, (option_text, _) in enumerate(q["options"], 1):
        print(f"    {i}. {option_text}")

    while True:
        try:
            raw = input(f"\n  Your answer (1–{len(q['options'])}): ").strip()
            idx = int(raw) - 1
            if 0 <= idx < len(q["options"]):
                return idx
            print(f"  Please enter a number between 1 and {len(q['options'])}.")
        except ValueError:
            print("  Please enter a number.")


def run_intake() -> UserProfile:
    """
    Runs the full intake questionnaire and returns a UserProfile.
    """
    print("\n" + "═"*52)
    print("  Eve — PCOS Subtype Intake")
    print("  This takes about 3 minutes.")
    print("  Your answers stay on your device.")
    print("═"*52)

    name = input("\n  What's your name (or nickname)? ").strip() or "User"

    print(dedent("""
      The following questions will help identify your likely
      PCOS subtype so Eve can give you more relevant research.

      There are no right or wrong answers — just pick the
      option that best describes your experience.
    """))

    input("  Press Enter to start...")

    raw_answers = {}
    total = len(QUESTIONS)

    for i, q in enumerate(QUESTIONS, 1):
        idx = ask_question(q, i, total)
        raw_answers[q["id"]] = idx

    # Score + classify
    scores  = score_answers(raw_answers)
    subtype = classify(scores)
    now     = datetime.now().isoformat()

    profile = UserProfile(
        subtype     = subtype,
        scores      = scores,
        raw_answers = raw_answers,
        name        = name,
        created_at  = now,
        updated_at  = now,
        min_year    = 2018,
    )

    return profile


def print_result(profile: UserProfile):
    """Prints the classification result in a readable format."""
    info = SUBTYPE_INFO[profile.subtype]

    print("\n" + "═"*52)
    print(f"  Result: {info['name']}")
    print("═"*52)
    print(f"\n  {info['summary']}\n")

    if profile.subtype == "unlikely_pcos":
        print(f"  Note: {info['focus']}")
        print(f"\n  Total symptom score: {sum(profile.scores.values())} (threshold: 6)")
        print(f"\n  This profile will be saved to: {PROFILE_FILE}")
        print("  You can still use Eve to explore general PCOS research.\n")
        return

    print(f"  Common symptoms:  {info['common']}")
    print(f"  Research focus:   {info['focus']}")

    print(f"\n  Score breakdown:")
    ranked = sorted(profile.scores.items(), key=lambda x: x[1], reverse=True)
    max_score = max(s for _, s in ranked) or 1
    for subtype, score in ranked:
        bar    = "█" * int((score / max_score) * 20)
        filled = f"{bar:<20}"
        label  = SUBTYPE_INFO[subtype]["name"]
        print(f"    {filled}  {score:2d}  {label}")

    print(f"\n  This profile will be saved to: {PROFILE_FILE}")
    print("  Eve will use it to filter research to your subtype automatically.\n")


def save_profile(profile: UserProfile):
    with open(PROFILE_FILE, "w", encoding="utf-8") as f:
        json.dump(profile.to_dict(), f, indent=2)
    print(f"  ✓ Profile saved to {PROFILE_FILE}")


def load_profile() -> UserProfile | None:
    """Returns saved profile, or None if not found."""
    if not os.path.exists(PROFILE_FILE):
        return None
    with open(PROFILE_FILE, "r", encoding="utf-8") as f:
        return UserProfile.from_dict(json.load(f))


def show_profile():
    profile = load_profile()
    if not profile:
        print(f"No profile found at {PROFILE_FILE}. Run without --show to create one.")
        return
    info = SUBTYPE_INFO[profile.subtype]
    print(f"\n  Name:    {profile.name}")
    print(f"  Subtype: {info['name']}")
    print(f"  Created: {profile.created_at[:10]}")
    print(f"  Updated: {profile.updated_at[:10]}")
    print(f"\n  Scores:  {profile.scores}")
    print(f"\n  {info['summary']}")
    print(f"  Focus:   {info['focus']}\n")


# ── Public API (used by eve.py in Step 3) ────────────────────────────────────

def get_or_create_profile(force_new: bool = False) -> UserProfile:
    """
    Returns existing profile if one exists, otherwise runs intake.
    Called by eve.py on startup.

    force_new=True runs the intake even if a profile already exists.
    """
    if not force_new:
        profile = load_profile()
        if profile:
            return profile

    profile = run_intake()
    print_result(profile)
    save_profile(profile)
    return profile


def update_subtype(new_subtype: str):
    """
    Manually override the subtype on an existing profile.
    Useful if the user says "actually I think I'm more HA than metabolic".
    """
    if new_subtype not in SUBTYPE_INFO:
        print(f"Unknown subtype '{new_subtype}'. Valid: {', '.join(SUBTYPE_INFO.keys())}")
        return
    profile = load_profile()
    if not profile:
        print("No profile found. Run classify_subtype.py first.")
        return
    profile.subtype    = new_subtype
    profile.updated_at = datetime.now().isoformat()
    save_profile(profile)
    print(f"  ✓ Subtype updated to: {SUBTYPE_INFO[new_subtype]['name']}")


# ── Main ─────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="PCOS subtype intake questionnaire")
    p.add_argument("--show",  action="store_true", help="Print saved profile")
    p.add_argument("--reset", action="store_true", help="Delete profile and re-run intake")
    p.add_argument("--set-subtype", type=str,      help="Manually set subtype (HA/OB_metabolic/reproductive/general)")
    return p.parse_args()


def main():
    args = parse_args()

    if args.show:
        show_profile()
        return

    if args.set_subtype:
        update_subtype(args.set_subtype)
        return

    if args.reset and os.path.exists(PROFILE_FILE):
        os.remove(PROFILE_FILE)
        print(f"  Profile deleted.")

    profile = get_or_create_profile()

    print(f"\n  Next step: python eve.py")
    print(f"  Eve will now personalise answers for {SUBTYPE_INFO[profile.subtype]['name']}.\n")


if __name__ == "__main__":
    main()