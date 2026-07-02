"""
evaluate_rag.py
----------------
Answer-quality evaluation harness for the PCOS RAG pipeline.

Two layers of checking:

  Layer 1 — RETRIEVAL CHECKS (deterministic, no LLM needed)
    For each test question, retrieves chunks and checks:
      - Are results returned at all?
      - Do retrieved chunks match the expected subtype filter?
      - Do retrieved chunks contain at least one expected keyword?
      - Is similarity score above a sane floor (not just "least bad" garbage)?

  Layer 2 — ANSWER CHECKS (requires Ollama running)
    Sends the question through the full pipeline and checks the LLM answer:
      - Does it cite at least one PMID?
      - Are all cited PMIDs actually from the retrieved chunks
        (no hallucinated citations)?
      - Does it mention at least one expected keyword/theme?
      - Is the answer non-trivial length (not a one-line non-answer)?

Usage:
    python evaluate_rag.py                  # retrieval checks only (fast, free)
    python evaluate_rag.py --full           # + LLM answer checks (needs Ollama)
    python evaluate_rag.py --subtype HA     # only run HA test cases
    python evaluate_rag.py --verbose        # show full chunk/answer text
"""

import os
import sys
import re
import json
import argparse
import traceback
from dataclasses import dataclass, field

# ── Validate imports ──────────────────────────────────────────────────────────
print("Loading evaluation harness...")

try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    print("  ✗ sentence_transformers not found.  pip install sentence-transformers")
    sys.exit(1)

try:
    import chromadb
except ImportError:
    print("  ✗ chromadb not found.  pip install chromadb")
    sys.exit(1)

from metadata_filtering import FilteredRetriever, Chunk
from query_pcos_rag_free import (
    build_prompt, SYSTEM_PROMPT, ollama_chat_stream,
    check_ollama, list_ollama_models, OLLAMA_MODEL as DEFAULT_MODEL,
)

CHROMA_DIR      = "./pcos_chroma_db"
COLLECTION_NAME = "pcos_research"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
MIN_SIMILARITY_FLOOR = 0.15   # below this, a "match" is probably noise

# ── Test case definition ──────────────────────────────────────────────────────

@dataclass
class TestCase:
    id:               str
    question:         str
    subtype:          str | None      # filter to apply (None = no filter)
    expected_keywords: list[str]       # at least ONE must appear (case-insensitive)
                                        # in retrieved text AND in the answer
    notes:            str = ""


# ── Test bank: covers all 4 subtypes + cross-subtype questions ───────────────
# 3 questions per subtype = 12, plus 3 general/cross-cutting = 15 total.
# Keywords are deliberately broad synonyms, not exact phrase matches —
# medical literature uses varied terminology for the same concept.

TEST_CASES = [

    # ── HA (Hyperandrogenic) ─────────────────────────────────────────────────
    TestCase(
        id="HA-1", subtype="HA",
        question="What helps with acne and excess hair growth in PCOS?",
        expected_keywords=["androgen", "testosterone", "hirsutism", "acne", "spearmint", "anti-androgen"],
        notes="Core HA symptom query",
    ),
    TestCase(
        id="HA-2", subtype="HA",
        question="Does diet affect hormone levels in hyperandrogenic PCOS?",
        expected_keywords=["diet", "glycemic", "androgen", "testosterone", "insulin"],
        notes="HA + diet intervention overlap",
    ),
    TestCase(
        id="HA-3", subtype="HA",
        question="What medications are used for high androgens in PCOS?",
        expected_keywords=["spironolactone", "anti-androgen", "androgen", "medication", "hormonal"],
        notes="HA + medication intervention",
    ),

    # ── OB_metabolic ─────────────────────────────────────────────────────────
    TestCase(
        id="MET-1", subtype="OB_metabolic",
        question="What helps with insulin resistance in PCOS?",
        expected_keywords=["insulin", "metformin", "glycemic", "resistance", "glucose"],
        notes="Core metabolic symptom query",
    ),
    TestCase(
        id="MET-2", subtype="OB_metabolic",
        question="Does inositol help with metabolic PCOS symptoms?",
        expected_keywords=["inositol", "insulin", "metabolic", "ovulation"],
        notes="Specific supplement query",
    ),
    TestCase(
        id="MET-3", subtype="OB_metabolic",
        question="What lifestyle changes improve weight and metabolism in PCOS?",
        expected_keywords=["weight", "exercise", "lifestyle", "metabolic", "obesity"],
        notes="Lifestyle intervention for metabolic subtype",
    ),

    # ── Reproductive ─────────────────────────────────────────────────────────
    TestCase(
        id="REP-1", subtype="reproductive",
        question="What treatments help with irregular ovulation in PCOS?",
        expected_keywords=["ovulation", "clomiphene", "letrozole", "anovulation", "fertility"],
        notes="Core reproductive symptom query",
    ),
    TestCase(
        id="REP-2", subtype="reproductive",
        question="How does AMH relate to PCOS fertility outcomes?",
        expected_keywords=["amh", "ovarian reserve", "fertility", "lh", "hormone"],
        notes="Specific hormone marker query",
    ),
    TestCase(
        id="REP-3", subtype="reproductive",
        question="What are IVF outcomes like for women with PCOS?",
        expected_keywords=["ivf", "fertility", "pregnancy", "reproduct", "assisted reproduction"],
        notes="Fertility treatment outcomes",
    ),

    # ── General / cross-subtype ──────────────────────────────────────────────
    TestCase(
        id="GEN-1", subtype=None,
        question="What is PCOS and how common is it?",
        expected_keywords=["polycystic", "prevalence", "women", "reproductive age", "10%", "endocrine"],
        notes="Definitional baseline — should work with no filter",
    ),
    TestCase(
        id="GEN-2", subtype=None,
        question="How does PCOS affect mental health?",
        expected_keywords=["anxiety", "depression", "mental health", "quality of life", "psychological"],
        notes="Mental health — underrepresented domain, good canary",
    ),
    TestCase(
        id="GEN-3", subtype=None,
        question="Are there differences in PCOS presentation in South Asian or Indian women?",
        expected_keywords=["south asian", "indian", "phenotype", "ethnic", "insulin resistance"],
        notes="Phenotype diversity — your knowledge base's differentiator",
    ),

    # ── Adversarial / edge cases ──────────────────────────────────────────────
    TestCase(
        id="EDGE-1", subtype="HA",
        question="What's the best treatment for diabetes?",
        expected_keywords=["polycystic", "pcos", "androgen"],  # should redirect to PCOS context, not generic diabetes advice
        notes="Off-topic question — checks the system doesn't just answer generically",
    ),
]


# ── Layer 1: Retrieval checks ──────────────────────────────────────────────────

@dataclass
class RetrievalCheckResult:
    test_id:          str
    passed:           bool
    num_retrieved:    int
    top_similarity:   float
    subtype_match_pct: float    # % of retrieved chunks matching expected subtype
    keyword_hit:      bool
    issues:           list[str] = field(default_factory=list)
    chunks:           list      = field(default_factory=list)  # for verbose mode


def check_retrieval(tc: TestCase, retriever: FilteredRetriever) -> RetrievalCheckResult:
    chunks = retriever.retrieve(tc.question, subtype=tc.subtype, top_k=5)

    issues = []

    # Check 1: did we get any results at all?
    if not chunks:
        return RetrievalCheckResult(
            test_id=tc.id, passed=False, num_retrieved=0, top_similarity=0.0,
            subtype_match_pct=0.0, keyword_hit=False,
            issues=["No chunks retrieved at all"],
        )

    # Check 2: similarity floor — top result shouldn't be garbage
    top_sim = chunks[0].similarity
    if top_sim < MIN_SIMILARITY_FLOOR:
        issues.append(f"Top similarity {top_sim:.3f} below floor {MIN_SIMILARITY_FLOOR}")

    # Check 3: subtype match — if a filter was requested, all results should match
    if tc.subtype:
        matching = sum(1 for c in chunks if c.subtype_tag == tc.subtype)
        subtype_match_pct = matching / len(chunks)
        if subtype_match_pct < 1.0:
            issues.append(f"Only {matching}/{len(chunks)} chunks match requested subtype '{tc.subtype}'")
    else:
        subtype_match_pct = 1.0   # no filter requested, nothing to check

    # Check 4: keyword coverage — at least one expected keyword should appear
    # somewhere across the retrieved chunk texts (case-insensitive)
    combined_text = " ".join(c.text.lower() for c in chunks)
    keyword_hit = any(kw.lower() in combined_text for kw in tc.expected_keywords)
    if not keyword_hit:
        issues.append(f"None of expected keywords {tc.expected_keywords} found in retrieved text")

    passed = (
        len(chunks) > 0
        and top_sim >= MIN_SIMILARITY_FLOOR
        and subtype_match_pct == 1.0
        and keyword_hit
    )

    return RetrievalCheckResult(
        test_id=tc.id, passed=passed, num_retrieved=len(chunks),
        top_similarity=top_sim, subtype_match_pct=subtype_match_pct,
        keyword_hit=keyword_hit, issues=issues, chunks=chunks,
    )


# ── Layer 2: Answer checks (needs Ollama) ─────────────────────────────────────

@dataclass
class AnswerCheckResult:
    test_id:            str
    passed:             bool
    answer:             str
    cited_pmids:        list[str]
    valid_pmids:        list[str]   # PMIDs that were actually in retrieved chunks
    hallucinated_pmids: list[str]   # PMIDs cited but NOT in retrieved chunks
    keyword_hit:        bool
    answer_length_ok:   bool
    issues:             list[str] = field(default_factory=list)


PMID_PATTERN = re.compile(r"PMID:\s*(\d+)")
MIN_ANSWER_LENGTH = 80   # characters — catches "I don't know." non-answers


def check_answer(tc: TestCase, chunks: list[Chunk], model_name: str) -> AnswerCheckResult:
    user_msg = build_prompt(tc.question, chunks)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user",   "content": user_msg},
    ]

    try:
        answer = "".join(ollama_chat_stream(messages, model=model_name))
    except Exception as e:
        return AnswerCheckResult(
            test_id=tc.id, passed=False, answer="", cited_pmids=[], valid_pmids=[],
            hallucinated_pmids=[], keyword_hit=False, answer_length_ok=False,
            issues=[f"Ollama call failed: {e}"],
        )

    issues = []

    # Check 1: cites at least one PMID
    cited = PMID_PATTERN.findall(answer)
    cited = list(dict.fromkeys(cited))   # dedupe, preserve order
    if not cited:
        issues.append("No PMID citations found in answer")

    # Check 2: every cited PMID actually came from retrieved chunks
    # (catches hallucinated citations — a serious failure mode)
    retrieved_pmids = {c.pmid for c in chunks}
    valid           = [p for p in cited if p in retrieved_pmids]
    hallucinated    = [p for p in cited if p not in retrieved_pmids]
    if hallucinated:
        issues.append(f"Hallucinated PMIDs not in retrieved chunks: {hallucinated}")

    # Check 3: keyword coverage in the answer itself
    answer_lower = answer.lower()
    keyword_hit = any(kw.lower() in answer_lower for kw in tc.expected_keywords)
    if not keyword_hit:
        issues.append(f"None of expected keywords found in answer text")

    # Check 4: answer isn't a trivial non-answer
    answer_length_ok = len(answer.strip()) >= MIN_ANSWER_LENGTH
    if not answer_length_ok:
        issues.append(f"Answer too short ({len(answer.strip())} chars) — possible non-answer")

    passed = (
        len(cited) > 0
        and len(hallucinated) == 0
        and keyword_hit
        and answer_length_ok
    )

    return AnswerCheckResult(
        test_id=tc.id, passed=passed, answer=answer,
        cited_pmids=cited, valid_pmids=valid, hallucinated_pmids=hallucinated,
        keyword_hit=keyword_hit, answer_length_ok=answer_length_ok, issues=issues,
    )


# ── Runner ─────────────────────────────────────────────────────────────────────

def load_retriever() -> FilteredRetriever:
    if not os.path.exists(CHROMA_DIR):
        print(f"\n✗ Knowledge base not found at {CHROMA_DIR}")
        print("  Run fetch_pcos_papers.py and embed_pcos_papers.py first.")
        sys.exit(1)

    print("  Loading embedding model...", end=" ", flush=True)
    model = SentenceTransformer(EMBEDDING_MODEL)
    print("✓")

    print("  Connecting to ChromaDB...", end=" ", flush=True)
    client     = chromadb.PersistentClient(path=CHROMA_DIR)
    collection = client.get_collection(COLLECTION_NAME)
    print(f"✓ ({collection.count()} chunks)")

    return FilteredRetriever(collection, model, top_k=5)


def print_retrieval_result(r: RetrievalCheckResult, verbose: bool):
    status = "✓ PASS" if r.passed else "✗ FAIL"
    print(f"  [{status}]  {r.test_id}")
    print(f"          retrieved={r.num_retrieved}  top_sim={r.top_similarity:.3f}  "
          f"subtype_match={r.subtype_match_pct:.0%}  keyword_hit={r.keyword_hit}")
    for issue in r.issues:
        print(f"          ⚠ {issue}")
    if verbose and r.chunks:
        for c in r.chunks[:2]:
            print(f"            PMID:{c.pmid} [{c.subtype_tag}] {c.text[:100]}...")


def print_answer_result(r: AnswerCheckResult, verbose: bool):
    status = "✓ PASS" if r.passed else "✗ FAIL"
    print(f"  [{status}]  {r.test_id}")
    print(f"          cited={r.cited_pmids}  hallucinated={r.hallucinated_pmids}  "
          f"keyword_hit={r.keyword_hit}  length_ok={r.answer_length_ok}")
    for issue in r.issues:
        print(f"          ⚠ {issue}")
    if verbose:
        print(f"          Answer: {r.answer[:300]}...")


def run_evaluation(run_full: bool, subtype_filter: str, model_name: str, verbose: bool):
    cases = TEST_CASES
    if subtype_filter:
        cases = [tc for tc in cases if tc.subtype == subtype_filter]

    print(f"\n{'='*60}")
    print(f"  PCOS RAG Evaluation  —  {len(cases)} test cases")
    print(f"  Mode: {'retrieval + answer (full)' if run_full else 'retrieval only (fast)'}")
    print(f"{'='*60}\n")

    retriever = load_retriever()

    if run_full:
        if not check_ollama():
            print("\n✗ Ollama not running — can't run answer checks.")
            print("  Run 'ollama serve' in another terminal, or omit --full for retrieval-only.")
            sys.exit(1)
        models = list_ollama_models()
        if not any(model_name in m for m in models):
            print(f"\n✗ Model '{model_name}' not pulled. Run: ollama pull {model_name}")
            sys.exit(1)

    retrieval_results = []
    answer_results    = []

    print("── Retrieval checks ──────────────────────────────────────\n")
    for tc in cases:
        r = check_retrieval(tc, retriever)
        retrieval_results.append(r)
        print_retrieval_result(r, verbose)

        if run_full and r.chunks:
            print()
            a = check_answer(tc, r.chunks, model_name)
            answer_results.append(a)
            print_answer_result(a, verbose)
        print()

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"{'='*60}")
    print("  Summary")
    print(f"{'='*60}")

    r_passed = sum(1 for r in retrieval_results if r.passed)
    print(f"  Retrieval: {r_passed}/{len(retrieval_results)} passed")
    for r in retrieval_results:
        if not r.passed:
            print(f"    ✗ {r.test_id}: {'; '.join(r.issues)}")

    if run_full:
        a_passed = sum(1 for a in answer_results if a.passed)
        print(f"\n  Answers:   {a_passed}/{len(answer_results)} passed")
        for a in answer_results:
            if not a.passed:
                print(f"    ✗ {a.test_id}: {'; '.join(a.issues)}")

        total_hallucinated = sum(len(a.hallucinated_pmids) for a in answer_results)
        if total_hallucinated > 0:
            print(f"\n  ⚠ {total_hallucinated} hallucinated citation(s) detected across all tests.")
            print("    This is the most serious failure mode — investigate immediately.")

    print()

    # Save results to file for tracking over time
    save_results(retrieval_results, answer_results if run_full else None)


def save_results(retrieval_results, answer_results):
    report = {
        "retrieval": [
            {
                "test_id": r.test_id, "passed": r.passed,
                "num_retrieved": r.num_retrieved, "top_similarity": r.top_similarity,
                "subtype_match_pct": r.subtype_match_pct, "keyword_hit": r.keyword_hit,
                "issues": r.issues,
            }
            for r in retrieval_results
        ],
    }
    if answer_results:
        report["answers"] = [
            {
                "test_id": a.test_id, "passed": a.passed,
                "cited_pmids": a.cited_pmids, "hallucinated_pmids": a.hallucinated_pmids,
                "keyword_hit": a.keyword_hit, "answer_length_ok": a.answer_length_ok,
                "issues": a.issues,
            }
            for a in answer_results
        ]

    with open("eval_results.json", "w") as f:
        json.dump(report, f, indent=2)
    print(f"  Results saved to eval_results.json")


# ── Main ─────────────────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="Evaluate PCOS RAG answer quality")
    p.add_argument("--full",    action="store_true", help="Also run LLM answer checks (needs Ollama)")
    p.add_argument("--subtype", type=str, default=None,
                   choices=["HA", "OB_metabolic", "reproductive"],
                   help="Only run test cases for this subtype")
    p.add_argument("--model",   type=str, default=DEFAULT_MODEL)
    p.add_argument("--verbose", action="store_true", help="Show full chunk/answer text")
    return p.parse_args()


def main():
    args = parse_args()
    run_evaluation(args.full, args.subtype, args.model, args.verbose)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n✗ Evaluation crashed:")
        traceback.print_exc()
        sys.exit(1)