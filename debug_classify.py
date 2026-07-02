"""
debug_classify.py
-----------------
Diagnose why classify_subtype.py crashed silently.
Run: python debug_classify.py
"""

import sys
import traceback

print(f"Python: {sys.version}")
print(f"Platform: {sys.platform}\n")

print("── Step 1: Basic imports ────────────────────────────────")
for mod in ["json", "os", "sys", "argparse", "dataclasses", "datetime", "textwrap"]:
    try:
        __import__(mod)
        print(f"  ✓ {mod}")
    except ImportError as e:
        print(f"  ✗ {mod}: {e}")

print("\n── Step 2: Import classify_subtype ─────────────────────")
try:
    import classify_subtype
    print("  ✓ imported successfully")
except SyntaxError as e:
    print(f"  ✗ SyntaxError on line {e.lineno}: {e.msg}")
    print(f"    {e.text}")
    sys.exit(1)
except Exception as e:
    print(f"  ✗ {type(e).__name__}: {e}")
    traceback.print_exc()
    sys.exit(1)

print("\n── Step 3: Check Python version compatibility ───────────")
major, minor = sys.version_info[:2]
print(f"  Python {major}.{minor}")
if major == 3 and minor < 10:
    print("  ⚠ classify_subtype uses 'X | Y' union type hints (Python 3.10+)")
    print("  This is the most likely cause of a silent crash on Python 3.9 or earlier.")
    print("  Fix: update Python to 3.10+ OR run:  python debug_classify.py  to see the fix.")
else:
    print("  ✓ Python version supports all type hint syntax used")

print("\n── Step 4: Run classify() directly ─────────────────────")
try:
    from classify_subtype import score_answers, classify, QUESTIONS, SUBTYPE_INFO
    test = {q["id"]: 0 for q in QUESTIONS}
    scores = score_answers(test)
    result = classify(scores)
    print(f"  ✓ classify() works: all-zero answers → '{result}'")
except Exception as e:
    print(f"  ✗ {type(e).__name__}: {e}")
    traceback.print_exc()

print("\n── Step 5: Check profile file ───────────────────────────")
import os
if os.path.exists("user_profile.json"):
    try:
        import json
        with open("user_profile.json") as f:
            p = json.load(f)
        print(f"  ✓ user_profile.json exists — subtype: {p.get('subtype','?')}")
    except Exception as e:
        print(f"  ✗ user_profile.json exists but is corrupt: {e}")
else:
    print("  — user_profile.json not found (first run, that's fine)")

print("\nDone. Paste this output and we'll know exactly what to fix.\n")