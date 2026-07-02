"""
eve.py
------
The main PCOS agent. Wires together:
  classify_subtype  → who you are (your PCOS subtype)
  symptom_tracker   → how you've been feeling (recent logs)
  metadata_filtering → personalised retrieval (subtype-filtered research)
  query_pcos_rag_free → Ollama LLM for cited answers

First run:
  - Runs intake questionnaire → saves user_profile.json
  - Prompts to log today's symptoms

Every run:
  - Loads profile → sets subtype filter automatically
  - Nudges daily logging if not yet done today
  - Opens a chat loop with full conversation memory
  - Injects recent symptom history into every query

Usage:
  python eve.py                  # start Eve
  python eve.py --reset-profile  # redo intake questionnaire
  python eve.py --log            # just log today, then exit
  python eve.py --summary        # show symptom summary, then exit
"""

import os
import sys
import json
import argparse
import traceback
import urllib.request
import urllib.error
from datetime import date

# ── Validate local modules exist ──────────────────────────────────────────────
REQUIRED_FILES = [
    "classify_subtype.py",
    "symptom_tracker.py",
    "metadata_filtering.py",
    "query_pcos_rag_free.py",
]
missing = [f for f in REQUIRED_FILES if not os.path.exists(f)]
if missing:
    print("\n✗ Missing files in this folder:")
    for f in missing:
        print(f"  - {f}")
    print("\nMake sure all Eve scripts are in the same directory.")
    sys.exit(1)

# ── Validate third-party imports ──────────────────────────────────────────────
print("Loading Eve...")
errors = []

try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    errors.append("sentence-transformers   →  pip install sentence-transformers")

try:
    import chromadb
except ImportError:
    errors.append("chromadb               →  pip install chromadb")

if errors:
    print("\n✗ Missing packages:")
    for e in errors:
        print(f"  pip install {e.split('→')[0].strip()}")
    sys.exit(1)

# ── Import local modules ──────────────────────────────────────────────────────
from classify_subtype import (
    get_or_create_profile, load_profile, save_profile,
    SUBTYPE_INFO, UserProfile,
)
from symptom_tracker import (
    log_today, already_logged_today,
    build_context_snippet, print_summary,
)
from metadata_filtering import FilteredRetriever

# Re-use Ollama helpers from query_pcos_rag_free
sys.path.insert(0, ".")
from query_pcos_rag_free import (
    ollama_chat_stream, check_ollama, list_ollama_models,
    OLLAMA_URL, build_prompt, SYSTEM_PROMPT as RAG_SYSTEM_PROMPT,
)

# ── Config ────────────────────────────────────────────────────────────────────

CHROMA_DIR      = "./pcos_chroma_db"
COLLECTION_NAME = "pcos_research"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
OLLAMA_MODEL    = "llama3.2"
TOP_K           = 5

# ── System prompt (extends the RAG prompt with symptom context) ───────────────

def build_system_prompt(profile: UserProfile, symptom_context: str) -> str:
    """
    Builds the full system prompt for this session.
    Combines:
      - The base RAG citation rules
      - The user's subtype context
      - Their recent symptom log
    """
    info = SUBTYPE_INFO[profile.subtype]

    subtype_block = (
        f"User profile:\n"
        f"  Name:    {profile.name}\n"
        f"  Subtype: {info['name']}\n"
        f"  Focus:   {info['focus']}\n"
    ) if profile.subtype != "unlikely_pcos" else (
        f"User profile:\n"
        f"  Name:    {profile.name}\n"
        f"  Note:    PCOS diagnosis not confirmed — answer general hormonal health questions.\n"
    )

    return (
        RAG_SYSTEM_PROMPT
        + f"\n\n{subtype_block}"
        + f"\n{symptom_context}"
        + "\n\nWhen relevant, connect your answer to the user's recent symptom pattern above."
    )


# ── EveAgent: the main conversation class ────────────────────────────────────

class EveAgent:
    """
    Holds the full session state:
      - user profile (subtype, name)
      - filtered retriever (ChromaDB + embedding model)
      - conversation history (last 6 turns)
      - system prompt (rebuilt each session with fresh symptom context)
    """

    MAX_TURNS = 6

    def __init__(self, profile: UserProfile, retriever: FilteredRetriever):
        self.profile   = profile
        self.retriever = retriever
        self.history   = []

        # Build symptom context once per session
        self.symptom_context = build_context_snippet(n=3)

        # Build system prompt once per session
        self.system_prompt = build_system_prompt(profile, self.symptom_context)

        # Subtype filter — None for unlikely_pcos (search all papers)
        self.subtype_filter = (
            profile.subtype
            if profile.subtype not in ("unlikely_pcos", "general")
            else None
        )

    def ask(self, question: str, verbose: bool = True) -> str:
        """
        One full turn:
          1. Retrieve relevant research chunks (subtype-filtered)
          2. Build prompt with chunks + question
          3. Send full history to Ollama
          4. Stream response
          5. Update history
        """
        # 1. Retrieve
        chunks = self.retriever.retrieve(
            question,
            subtype  = self.subtype_filter,
            min_year = self.profile.min_year,
        )

        if verbose:
            self.retriever.print_retrieval_info(chunks)

        # 2. Build user message
        user_msg = build_prompt(question, chunks)

        # 3. Assemble full message list: system + history + this turn
        messages = [{"role": "system", "content": self.system_prompt}]
        messages += self.history
        messages.append({"role": "user", "content": user_msg})

        # 4. Stream response
        print("\n── Eve ──────────────────────────────────────────────\n")
        full_response = ""
        try:
            for token in ollama_chat_stream(messages, model=OLLAMA_MODEL):
                print(token, end="", flush=True)
                full_response += token
        except urllib.error.URLError:
            print("\n✗ Lost connection to Ollama.")
            print("  Make sure 'ollama serve' is running in another terminal.")
            return ""
        print("\n")

        # 5. Update history (cap at MAX_TURNS pairs)
        self.history.append({"role": "user",      "content": user_msg})
        self.history.append({"role": "assistant",  "content": full_response})
        if len(self.history) > self.MAX_TURNS * 2:
            self.history = self.history[-(self.MAX_TURNS * 2):]

        return full_response


# ── Startup checks ────────────────────────────────────────────────────────────

def check_ollama_ready(model: str = OLLAMA_MODEL) -> bool:
    """Returns True if Ollama is running and the model is pulled."""
    if not check_ollama():
        print("\n✗ Ollama is not running.")
        print("  1. Download: https://ollama.com/download")
        print("  2. Open a new terminal and run: ollama serve")
        print(f"  3. Pull the model:              ollama pull {model}")
        return False

    models = list_ollama_models()
    if not any(model in m for m in models):
        print(f"\n✗ Model '{model}' not pulled yet.")
        print(f"  Run in a new terminal: ollama pull {model}")
        print(f"\n  (Smaller option if RAM is limited: ollama pull llama3.2:1b)")
        return False

    return True


def load_knowledge_base():
    """Loads ChromaDB + embedding model. Exits with helpful message if not built."""
    if not os.path.exists(CHROMA_DIR):
        print(f"\n✗ Knowledge base not found at: {CHROMA_DIR}")
        print("  Build it first:")
        print("    python fetch_pcos_papers.py")
        print("    python embed_pcos_papers.py")
        sys.exit(1)

    print("  Loading embedding model...", end=" ", flush=True)
    model = SentenceTransformer(EMBEDDING_MODEL)
    print("✓")

    print("  Connecting to ChromaDB...", end=" ", flush=True)
    client     = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = client.get_collection(COLLECTION_NAME)
    count      = collection.count()
    print(f"✓  ({count} chunks)")

    retriever = FilteredRetriever(collection, model, top_k=TOP_K)
    return retriever


# ── Daily log nudge ───────────────────────────────────────────────────────────

def maybe_prompt_daily_log():
    """
    If the user hasn't logged today, ask if they want to now.
    Logging first means the symptom context in the LLM prompt is current.
    """
    if already_logged_today():
        return

    print("\n  📋 You haven't logged today's symptoms yet.")
    raw = input("  Log now before we start? (y/n, Enter = skip): ").strip().lower()
    if raw in ("y", "yes"):
        log_today()
        print()


# ── Banner ────────────────────────────────────────────────────────────────────

def print_banner(profile: UserProfile):
    info = SUBTYPE_INFO[profile.subtype]
    print("\n" + "═"*54)
    print("  Eve — Your PCOS Research Companion")
    print(f"  Hi {profile.name} 👋  |  {info['name']}")
    print("═"*54)
    print("""
  Commands:
    ask anything        → cited answer from research
    log                 → log today's symptoms
    summary             → show recent symptom summary
    stats               → knowledge base breakdown
    subtype             → show your current subtype
    reset profile       → redo the intake questionnaire
    quit                → exit
""")


# ── REPL ─────────────────────────────────────────────────────────────────────

def run_chat(agent: EveAgent):
    """Main conversation loop."""

    while True:
        try:
            user_input = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n\n  Goodbye. Take care of yourself 💜\n")
            break

        if not user_input:
            continue

        low = user_input.lower()

        # ── Built-in commands ─────────────────────────────────────────────────
        if low in ("quit", "exit", "q", "bye"):
            print("\n  Goodbye. Take care of yourself 💜\n")
            break

        if low in ("log", "log today"):
            log_today(force=False)
            # Refresh symptom context so next answers use today's data
            agent.symptom_context = build_context_snippet(n=3)
            agent.system_prompt   = build_system_prompt(agent.profile, agent.symptom_context)
            print()
            continue

        if low in ("insights", "weekly"):
            from weekly_insights import generate_report
            report = generate_report(days=14)
            print("\n" + report.to_text() + "\n")
            continue

        if low in ("summary", "history"):
            print_summary(7)
            continue

        if low == "stats":
            s = agent.retriever.get_collection_stats()
            print(f"\n  Knowledge base: {s['total_chunks']} total chunks")
            for tag, count in sorted(s["by_subtype"].items()):
                bar = "█" * (count // 3)
                print(f"    {tag:<20} {bar}  {count}")
            print()
            continue

        if low == "subtype":
            info = SUBTYPE_INFO[agent.profile.subtype]
            print(f"\n  Your subtype: {info['name']}")
            print(f"  {info['summary']}")
            filter_note = (
                f"  Research filter: subtype_tag = '{agent.subtype_filter}'"
                if agent.subtype_filter
                else "  Research filter: none (searching all papers)"
            )
            print(filter_note + "\n")
            continue
        
        if low in ("insights", "weekly"):
            from weekly_insights import generate_report
            report = generate_report(days=14)
            print("\n" + report.to_text() + "\n")
            continue

        if low in ("reset profile", "reset"):
            print("\n  Resetting profile — you'll redo the intake questionnaire.\n")
            import classify_subtype as cs
            if os.path.exists(cs.PROFILE_FILE):
                os.remove(cs.PROFILE_FILE)
            new_profile = get_or_create_profile(force_new=True)
            agent.profile        = new_profile
            agent.subtype_filter = (
                new_profile.subtype
                if new_profile.subtype not in ("unlikely_pcos", "general")
                else None
            )
            agent.system_prompt = build_system_prompt(new_profile, agent.symptom_context)
            agent.history       = []
            print()
            continue

        # ── Research question → RAG pipeline ─────────────────────────────────
        agent.ask(user_input)


# ── Main ─────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="Eve — PCOS Research Companion")
    p.add_argument("--reset-profile", action="store_true", help="Redo intake questionnaire")
    p.add_argument("--log",           action="store_true", help="Log today's symptoms and exit")
    p.add_argument("--summary",       action="store_true", help="Show symptom summary and exit")
    p.add_argument("--model",         type=str, default=OLLAMA_MODEL, help="Ollama model to use")
    return p.parse_args()


def main():
    global OLLAMA_MODEL
    args = parse_args()
    OLLAMA_MODEL = args.model

    print("\n" + "─"*54)

    # ── Handle simple flag-only commands first (no Ollama needed) ────────────
    if args.log:
        log_today()
        return

    if args.summary:
        print_summary(7)
        return

    # ── Check Ollama ──────────────────────────────────────────────────────────
    if not check_ollama_ready(OLLAMA_MODEL):
        sys.exit(1)
    print("  ✓ Ollama ready")

    # ── Load knowledge base ───────────────────────────────────────────────────
    retriever = load_knowledge_base()

    # ── Profile: first run or reset ───────────────────────────────────────────
    if args.reset_profile and os.path.exists("user_profile.json"):
        os.remove("user_profile.json")

    profile = get_or_create_profile()

    # ── Daily log nudge ───────────────────────────────────────────────────────
    maybe_prompt_daily_log()

    # ── Build agent ───────────────────────────────────────────────────────────
    agent = EveAgent(profile, retriever)

    # ── Banner + chat ─────────────────────────────────────────────────────────
    print_banner(profile)
    run_chat(agent)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n✗ Eve crashed. Full error:")
        traceback.print_exc()
        sys.exit(1)
