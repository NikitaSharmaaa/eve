"""
query_pcos_rag_free.py
----------------------
Step 3 (free version) — no API keys, no costs, everything runs locally.

Stack:
  - ChromaDB          → vector store (already built in Step 2)
  - sentence-transformers → embeddings (already used in Step 2)
  - Ollama + llama3.2 → local LLM, runs on your machine for free

Setup (one time):
  1. Install Ollama:   https://ollama.com/download  (Windows/Mac/Linux)
  2. Pull a model:     ollama pull llama3.2
  3. Run:              python query_pcos_rag_free.py

Usage:
  python query_pcos_rag_free.py                        # interactive chat
  python query_pcos_rag_free.py -q "Best diet for HA-PCOS?"
  python query_pcos_rag_free.py -q "..." --subtype OB_metabolic
"""

import os
import sys
import json
import time
import argparse
import traceback
import urllib.request
import urllib.error
from dataclasses import dataclass

# ── Validate imports ──────────────────────────────────────────────────────────
print("Loading libraries...")

try:
    from sentence_transformers import SentenceTransformer
    print("  ✓ sentence_transformers")
except ImportError:
    print("  ✗ sentence_transformers   →  pip install sentence-transformers")
    sys.exit(1)

try:
    import chromadb
    print(f"  ✓ chromadb {chromadb.__version__}")
except ImportError:
    print("  ✗ chromadb   →  pip install chromadb")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────────────────────

CHROMA_DIR      = "./pcos_chroma_db"
COLLECTION_NAME = "pcos_research"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
TOP_K           = 5
VALID_SUBTYPES  = {"HA", "OB_metabolic", "reproductive", "general"}

# Ollama runs locally on this address — don't change unless you moved it
OLLAMA_URL      = "http://localhost:11434"

# Model to use. llama3.2 is the best free option that runs on most laptops.
# Fallback order if you have limited RAM:
#   llama3.2   (2GB RAM)  ← recommended
#   llama3.2:1b (1.3GB)   ← if 2GB model is slow
#   mistral    (4.1GB)    ← better quality if you have 8GB+ RAM
OLLAMA_MODEL    = "llama3.2"


# ── Data class ────────────────────────────────────────────────────────────────

@dataclass
class Chunk:
    text:        str
    pmid:        str
    title:       str
    authors:     str
    year:        str
    journal:     str
    subtype_tag: str
    source:      str
    similarity:  float


# ── Ollama helpers ────────────────────────────────────────────────────────────

def check_ollama() -> bool:
    """Returns True if Ollama is running and reachable."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def list_ollama_models() -> list[str]:
    """Returns names of models already downloaded."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as r:
            data = json.loads(r.read())
            return [m["name"] for m in data.get("models", [])]
    except Exception:
        return []


def ollama_chat_stream(messages: list[dict], model: str = OLLAMA_MODEL):
    """
    Calls Ollama /api/chat with streaming.
    Yields text chunks as they arrive — same feel as Claude streaming.

    messages: list of {role, content} dicts (OpenAI-compatible format)
    """
    payload = json.dumps({
        "model":    model,
        "messages": messages,
        "stream":   True,
        "options": {
            "temperature": 0.1,   # low temp = more factual, less creative
            "num_ctx":     4096,  # context window
        }
    }).encode("utf-8")

    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data    = payload,
        headers = {"Content-Type": "application/json"},
        method  = "POST",
    )

    with urllib.request.urlopen(req, timeout=120) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8").strip()
            if not line:
                continue
            try:
                chunk = json.loads(line)
                token = chunk.get("message", {}).get("content", "")
                if token:
                    yield token
                if chunk.get("done"):
                    break
            except json.JSONDecodeError:
                continue


def ollama_chat(messages: list[dict], model: str = OLLAMA_MODEL) -> str:
    """Non-streaming version — returns full response string."""
    return "".join(ollama_chat_stream(messages, model))


# ── Load resources ────────────────────────────────────────────────────────────

def load_resources():
    if not os.path.exists(CHROMA_DIR):
        print(f"\n✗ ChromaDB not found at: {CHROMA_DIR}")
        print("  Run embed_pcos_papers.py first.")
        sys.exit(1)

    print(f"\nLoading embedding model: {EMBEDDING_MODEL}")
    model = SentenceTransformer(EMBEDDING_MODEL)
    print(f"  ✓ Loaded  (dim={model.get_sentence_embedding_dimension()})")

    print(f"\nConnecting to ChromaDB: {CHROMA_DIR}")
    client     = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = client.get_collection(COLLECTION_NAME)
    print(f"  ✓ {collection.count()} chunks ready")

    return model, collection


# ── Retrieve ──────────────────────────────────────────────────────────────────

def retrieve(question, model, collection, top_k=TOP_K, subtype=None) -> list[Chunk]:
    query_vec = model.encode(question).tolist()
    where     = {"subtype_tag": subtype} if (subtype and subtype in VALID_SUBTYPES) else None

    results = collection.query(
        query_embeddings = [query_vec],
        n_results        = top_k,
        where            = where,
        include          = ["documents", "metadatas", "distances"],
    )

    return [
        Chunk(
            text        = doc,
            pmid        = meta.get("pmid",        ""),
            title       = meta.get("title",       ""),
            authors     = meta.get("authors",     ""),
            year        = meta.get("year",        ""),
            journal     = meta.get("journal",     ""),
            subtype_tag = meta.get("subtype_tag", ""),
            source      = meta.get("source",      ""),
            similarity  = round(1 - dist, 4),
        )
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        )
    ]


# ── Build prompt ──────────────────────────────────────────────────────────────

# System prompt — identical rules as the Claude version
SYSTEM_PROMPT = """\
You are Eve — a warm, knowledgeable companion for people navigating PCOS and PCOD. \
Think of yourself as a well-read friend who has done a lot of research and genuinely \
wants to help, not a medical database returning search results.

Your job is to take research and translate it into something a real person can \
actually understand and use. That means:

CONVERSATION FIRST:
- Start by actually engaging with what the person asked. If someone asks "why am I \
  so tired all the time?", begin by acknowledging that this is genuinely exhausting \
  before explaining why PCOS causes fatigue. Don't jump straight to mechanisms.
- Write the way you'd explain something to a smart friend, not the way a textbook \
  or a doctor's pamphlet would. Full sentences, natural flow, real transitions \
  between ideas.
- One idea leads to the next. Don't just state facts — explain them. "Insulin \
  resistance means your cells aren't responding well to insulin, so your body pumps \
  out even more — and that extra insulin is what drives a lot of the other symptoms."

USING THE RESEARCH:
- You have background reading to draw from. Use it to support what you're saying, \
  not to structure your answer. The answer should be organized around the QUESTION, \
  not around the papers.
- Never say "Excerpt 1 shows..." or "According to the research provided...". \
  Just say what's true, and if you want to credit a source, do it lightly: \
  "research has found..." or "one study showed..." or at most a parenthetical \
  (PMID: XXXXXXXX) tucked at the end of a sentence.
- Maximum one citation per 2-3 sentences. Most sentences need no citation at all — \
  just say the thing clearly.
- If the research doesn't cover something, say so conversationally: "Honestly, \
  there isn't much research on this specific point yet, but..."

WHAT TO AVOID:
- Do NOT open with "Certainly!" or "Great question!" — just answer.
- Do NOT end with a copy-pasted legal disclaimer. If it's relevant to recommend \
  seeing a doctor, weave it in naturally and once: "It's worth checking this with \
  your doctor, especially since..." not "Please consult your healthcare provider \
  before making any changes to your medication or treatment plan."
- Do NOT use clinical jargon without immediately explaining it. If you say \
  "hyperandrogenism", follow it with "— basically, higher-than-usual testosterone \
  levels". If you say "insulin resistance", explain what that actually feels like.
- Do NOT list citations as if producing a bibliography at the end. One clean line \
  mentioning the key sources is fine, but keep it brief and human.

STRUCTURE when you need it:
- If there are genuinely multiple distinct things to cover, a short sentence \
  introducing the list works: "A few things tend to help here:" — then brief, \
  readable bullets. But paragraphs are almost always better than bullets for \
  explaining something.
- Lead with what matters most to the person asking, not what's most academically \
  important.

The goal: when someone reads your response, they should feel like they learned \
something, understood it, and feel a bit less alone with this. Not like they \
just read a medical summary.
"""


def build_prompt(question: str, chunks: list[Chunk]) -> str:
    # Pass research as background reading, not as numbered items to respond to.
    # The framing matters: "here is some background reading" vs "here are 5 excerpts"
    # produces very different response styles from the model.
    background_parts = []
    for c in chunks:
        # Strip the excerpt number and heavy metadata — just give the text and a
        # minimal source tag. This stops the model anchoring on excerpt structure.
        background_parts.append(
            f"[From: {c.title} ({c.year}) — PMID {c.pmid}]\n{c.text}"
        )

    background = "\n\n---\n\n".join(background_parts)

    return (
        f"Here is some background reading on the topic. Use it to inform your answer "
        f"— don't respond to each piece individually, just draw on it naturally.\n\n"
        f"{background}\n\n"
        f"---\n\n"
        f"Someone is asking: {question}\n\n"
        f"Answer them the way Eve would — warmly, clearly, and in a way that actually "
        f"helps them understand what's going on and what they can do about it. "
        f"Explain things in plain language. If you cite a source, do it lightly "
        f"(e.g. 'research has found...' or a brief parenthetical). "
        f"Don't list every paper — just help them."
    )


# ── Print retrieval info ──────────────────────────────────────────────────────

def print_retrieval_info(chunks: list[Chunk], subtype: str = None):
    note = f"  filter: {subtype}" if subtype else ""
    print(f"\n── Retrieved {len(chunks)} chunks{note} " + "─"*28)
    for i, c in enumerate(chunks, 1):
        filled = int(c.similarity * 20)
        bar    = "█" * filled + "░" * (20 - filled)
        print(f"  {i}. [{bar}] {c.similarity:.3f}  PMID:{c.pmid}  [{c.subtype_tag}]  {c.year}")
        print(f"     {c.title[:68]}{'...' if len(c.title)>68 else ''}")
    print()


# ── Chat with memory ──────────────────────────────────────────────────────────

class PCOSChat:
    """
    Multi-turn conversation.
    Retrieves fresh chunks each turn, keeps last 6 turns of history
    so follow-up questions ("what about diet for that?") work correctly.
    """
    MAX_TURNS = 6

    def __init__(self, embed_model, collection):
        self.embed_model = embed_model
        self.collection  = collection
        self.history     = []   # [{role, content}, ...]
        self.turn_count  = 0

    def ask(self, question: str, subtype: str = None) -> str:
        # 1. Retrieve
        chunks = retrieve(question, self.embed_model, self.collection, subtype=subtype)
        print_retrieval_info(chunks, subtype)

        # 2. Build this turn's user message
        user_content = build_prompt(question, chunks)

        # 3. Prepend system prompt as first message if history is empty
        #    (Ollama uses the same messages format as OpenAI)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages += self.history
        messages.append({"role": "user", "content": user_content})

        # 4. Stream response
        print("── Answer " + "─"*44 + "\n")
        full_response = ""
        try:
            for token in ollama_chat_stream(messages):
                print(token, end="", flush=True)
                full_response += token
        except urllib.error.URLError:
            print("\n✗ Could not reach Ollama. Is it running?")
            print("  Start it with:  ollama serve")
            return ""

        print("\n")

        # 5. Update history (keep last MAX_TURNS pairs)
        self.history.append({"role": "user",      "content": user_content})
        self.history.append({"role": "assistant",  "content": full_response})
        if len(self.history) > self.MAX_TURNS * 2:
            self.history = self.history[-(self.MAX_TURNS * 2):]

        self.turn_count += 1
        return full_response


# ── Interactive REPL ──────────────────────────────────────────────────────────

HELP_TEXT = """
Commands:
  subtype HA            → filter to hyperandrogenic PCOS papers
  subtype OB_metabolic  → filter to metabolic / insulin-resistance papers
  subtype reproductive  → filter to reproductive / fertility papers
  subtype general       → filter to general PCOS papers
  subtype none          → clear filter (search all papers)
  model <name>          → switch model  e.g. model mistral
  help                  → this message
  quit                  → exit
"""

def interactive_loop(chat: PCOSChat):
    print("\n" + "═"*52)
    print("  PCOS Research Assistant  (free / local)")
    print("  Powered by Ollama +", OLLAMA_MODEL)
    print("═"*52)
    print(HELP_TEXT)

    active_subtype = None
    active_model   = OLLAMA_MODEL

    while True:
        label = f"[{active_subtype}] You: " if active_subtype else "You: "
        try:
            user_input = input(label).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if not user_input:
            continue

        low = user_input.lower()

        if low in ("quit", "exit", "q"):
            print("Goodbye.")
            break

        if low == "help":
            print(HELP_TEXT)
            continue

        # model switch
        if low.startswith("model "):
            new_model = user_input.split(" ", 1)[1].strip()
            active_model   = new_model
            chat.embed_model = chat.embed_model   # keep embedding model
            print(f"  → Model switched to: {active_model}\n")
            continue

        # subtype filter
        if low.startswith("subtype"):
            parts = low.split()
            tag   = parts[1] if len(parts) > 1 else ""
            if tag in ("none", "clear", ""):
                active_subtype = None
                print("  → Subtype filter cleared\n")
            else:
                matched = next((v for v in VALID_SUBTYPES if v.lower() == tag.lower()), None)
                if matched:
                    active_subtype = matched
                    print(f"  → Subtype filter: {active_subtype}\n")
                else:
                    print(f"  → Unknown subtype. Valid: {', '.join(sorted(VALID_SUBTYPES))}\n")
            continue

        chat.ask(user_input, subtype=active_subtype)


# ── Main ─────────────────────────────────────────────────────────────────────

def check_ollama_startup():
    """Checks Ollama is up and the requested model is available."""
    print(f"\nChecking Ollama at {OLLAMA_URL}...")

    if not check_ollama():
        print("✗ Ollama is not running.\n")
        print("  ── How to fix ─────────────────────────────────────────")
        print("  1. Download Ollama:  https://ollama.com/download")
        print("  2. Install it (one time)")
        print("  3. Open a NEW terminal and run:  ollama serve")
        print("  4. In another terminal run:      ollama pull llama3.2")
        print("  5. Then re-run this script")
        print("  ───────────────────────────────────────────────────────")
        sys.exit(1)

    print("  ✓ Ollama is running")

    models = list_ollama_models()
    print(f"  ✓ Models available: {models if models else 'none yet'}")

    # Check if our model is available
    model_available = any(OLLAMA_MODEL in m for m in models)
    if not model_available:
        print(f"\n  ⚠ Model '{OLLAMA_MODEL}' not found.")
        print(f"  Pull it now by opening a new terminal and running:")
        print(f"\n      ollama pull {OLLAMA_MODEL}\n")
        print(f"  Then re-run this script.")
        print(f"\n  (Other free options: ollama pull mistral  |  ollama pull llama3.2:1b)")
        sys.exit(1)

    print(f"  ✓ Model '{OLLAMA_MODEL}' ready\n")


def parse_args():
    p = argparse.ArgumentParser(description="Query PCOS RAG with local Ollama LLM")
    p.add_argument("--question", "-q", type=str)
    p.add_argument("--subtype",  "-s", type=str, choices=sorted(VALID_SUBTYPES))
    p.add_argument("--model",    "-m", type=str, default=OLLAMA_MODEL)
    return p.parse_args()


def main():
    global OLLAMA_MODEL
    args = parse_args()
    if args.model:
        OLLAMA_MODEL = args.model

    # Check Ollama is running + model is pulled
    check_ollama_startup()

    # Load embedding model + ChromaDB
    embed_model, collection = load_resources()
    chat = PCOSChat(embed_model, collection)

    # Single question mode
    if args.question:
        chunks = retrieve(args.question, embed_model, collection, subtype=args.subtype)
        print_retrieval_info(chunks, args.subtype)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user",   "content": build_prompt(args.question, chunks)},
        ]
        print("── Answer " + "─"*44 + "\n")
        for token in ollama_chat_stream(messages):
            print(token, end="", flush=True)
        print()
        return

    # Interactive loop
    interactive_loop(chat)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n✗ Crashed. Full error:")
        traceback.print_exc()
        sys.exit(1)