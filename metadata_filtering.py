"""
metadata_filtering.py
---------------------
Teaches and implements metadata filtering in ChromaDB for PCOS RAG.

Two things in one file:
  1. A clear explanation of how filtering works (with examples you can run)
  2. A FilteredRetriever class you can drop into query_pcos_rag_free.py

Run this file directly to see filtering in action with mock data:
    python metadata_filtering.py
"""

import json
import sys
import traceback
from dataclasses import dataclass, field

# ── PART 1: HOW FILTERING WORKS ───────────────────────────────────────────────
#
# ChromaDB stores two things alongside each vector:
#
#   document  → the raw text of the chunk
#   metadata  → a dict of scalar values you attach (str, int, float, bool)
#
# When you query, you can pass a `where` dict that filters BEFORE the
# similarity search runs. Only chunks matching the filter are even
# considered — the rest are invisible to the search.
#
# Basic filter:
#   where={"subtype_tag": "HA"}
#   → only chunks tagged HA are searched
#
# This matters because:
#   Without filter: "best diet?" → searches all 150 chunks
#                   → might return a reproductive-PCOS chunk first
#   With filter:    "best diet?" + subtype=OB_metabolic
#                   → only searches ~40 OB_metabolic chunks
#                   → always returns metabolic-relevant results
#
# ── FILTER OPERATORS ─────────────────────────────────────────────────────────
#
# ChromaDB uses MongoDB-style operators inside `where`:
#
#   {"field": "value"}              → exact match  (most common)
#   {"field": {"$eq":  "value"}}    → same as above, explicit
#   {"field": {"$ne":  "value"}}    → not equal
#   {"field": {"$in":  ["a","b"]}}  → field is one of these values
#   {"field": {"$nin": ["a","b"]}}  → field is NOT one of these values
#   {"field": {"$gt":  2020}}       → greater than  (works on int/float)
#   {"field": {"$gte": 2020}}       → greater than or equal
#   {"field": {"$lt":  2020}}       → less than
#   {"field": {"$lte": 2020}}       → less than or equal
#
# ── COMBINING FILTERS ────────────────────────────────────────────────────────
#
#   {"$and": [{"field1": "val1"}, {"field2": {"$gte": 2022}}]}
#   → field1 must equal val1 AND field2 must be >= 2022
#
#   {"$or": [{"subtype_tag": "HA"}, {"subtype_tag": "OB_metabolic"}]}
#   → subtype_tag is HA or OB_metabolic
#
# ── IMPORTANT CHROMADB 1.X RULES ─────────────────────────────────────────────
#
# 1. Metadata values must be scalar: str, int, float, or bool. No lists.
# 2. The field you filter on must exist in every chunk's metadata.
#    If some chunks are missing the field, the filter silently skips them.
# 3. $in and $nin require lists of the same type as the stored value.
# 4. You cannot filter on the document text itself — only metadata fields.
#
# ─────────────────────────────────────────────────────────────────────────────


# ── PART 2: FILTEREDRETRIEVER CLASS ──────────────────────────────────────────

try:
    import chromadb
    from sentence_transformers import SentenceTransformer
    DEPS_AVAILABLE = True
except ImportError:
    DEPS_AVAILABLE = False


@dataclass
class Chunk:
    text:             str
    pmid:             str
    title:            str
    authors:          str
    year:             str
    journal:          str
    subtype_tag:      str
    intervention_tag: str
    source:           str
    similarity:       float


class FilteredRetriever:
    """
    Wraps ChromaDB collection with smart metadata filtering.

    Usage:
        retriever = FilteredRetriever(collection, embed_model)

        # Single subtype
        chunks = retriever.retrieve("best diet?", subtype="OB_metabolic")

        # Multiple subtypes at once
        chunks = retriever.retrieve("best diet?", subtypes=["HA", "OB_metabolic"])

        # Subtype + year range
        chunks = retriever.retrieve("best diet?", subtype="HA", min_year=2022)

        # No filter — search everything
        chunks = retriever.retrieve("what is PCOS?")
    """

    VALID_SUBTYPES     = {"HA", "OB_metabolic", "reproductive", "general"}
    VALID_INTERVENTIONS = {
        "diet", "supplement", "medication", "lifestyle", "mental_health", "diagnosis", "general"
    }

    def __init__(self, collection, embed_model, top_k: int = 5):
        self.collection  = collection
        self.embed_model = embed_model
        self.top_k       = top_k

    # ── Filter builders ───────────────────────────────────────────────────────

    def _build_where(
        self,
        subtype:      str       = None,
        subtypes:     list[str] = None,
        intervention: str       = None,
        min_year:     int       = None,
        max_year:     int       = None,
    ) -> dict | None:
        """
        Builds a ChromaDB `where` filter.

        Examples:
          subtype="HA"
          → {"subtype_tag": "HA"}

          subtype="HA", intervention="supplement"
          → {"$and": [{"subtype_tag": "HA"}, {"intervention_tag": "supplement"}]}

          subtype="HA", min_year=2022
          → {"$and": [{"subtype_tag": "HA"}, {"year": {"$gte": 2022}}]}
        """
        conditions = []

        # ── Subtype condition ─────────────────────────────────────────────────
        if subtype and subtype in self.VALID_SUBTYPES:
            conditions.append({"subtype_tag": subtype})
        elif subtypes:
            valid = [s for s in subtypes if s in self.VALID_SUBTYPES]
            if len(valid) == 1:
                conditions.append({"subtype_tag": valid[0]})
            elif len(valid) > 1:
                conditions.append({"subtype_tag": {"$in": valid}})

        # ── Intervention condition ─────────────────────────────────────────────
        if intervention and intervention in self.VALID_INTERVENTIONS:
            conditions.append({"intervention_tag": intervention})

        # ── Year conditions (must be int for ChromaDB 1.x) ────────────────────
        if min_year:
            conditions.append({"year": {"$gte": int(min_year)}})
        if max_year:
            conditions.append({"year": {"$lte": int(max_year)}})


        if not conditions:
            return None
        if len(conditions) == 1:
            return conditions[0]
        return {"$and": conditions}

    # ── Core retrieve method ──────────────────────────────────────────────────

    def retrieve(
        self,
        question:     str,
        subtype:      str       = None,
        subtypes:     list[str] = None,
        intervention: str       = None,
        min_year:     int       = None,
        max_year:     int       = None,
        top_k:        int       = None,
    ) -> list[Chunk]:
        """
        Two-stage retrieval: metadata filter → semantic search.

        New: pass intervention="diet" / "supplement" / "medication" / "lifestyle"
        to narrow results to a specific kind of recommendation.

        Example:
          retrieve("what helps HA-PCOS?", subtype="HA", intervention="supplement")
          → only searches chunks about supplements for HA-PCOS
        """
        k     = top_k or self.top_k
        where = self._build_where(subtype, subtypes, intervention, min_year, max_year)

        query_vec = self.embed_model.encode(question).tolist()

        results = self.collection.query(
            query_embeddings = [query_vec],
            n_results        = k,
            where            = where,
            include          = ["documents", "metadatas", "distances"],
        )

        return [
            Chunk(
                text             = doc,
                pmid             = meta.get("pmid",             ""),
                title            = meta.get("title",            ""),
                authors          = meta.get("authors",          ""),
                year             = str(meta.get("year",         "")),
                journal          = meta.get("journal",          ""),
                subtype_tag      = meta.get("subtype_tag",      ""),
                intervention_tag = meta.get("intervention_tag", ""),
                source           = meta.get("source",           ""),
                similarity       = round(1 - dist, 4),
            )
            for doc, meta, dist in zip(
                results["documents"][0],
                results["metadatas"][0],
                results["distances"][0],
            )
        ]

    # ── Convenience methods ───────────────────────────────────────────────────

    def retrieve_for_profile(
        self,
        question:  str,
        profile:   dict,
    ) -> list[Chunk]:
        """
        Retrieves based on a user profile dict — the bridge between
        your intake questionnaire and the retriever.

        profile = {
            "subtype":  "OB_metabolic",   # from subtype classifier
            "concerns": ["insulin", "weight"],
            "min_year": 2020,             # optional: only recent papers
        }
        """
        return self.retrieve(
            question,
            subtype  = profile.get("subtype"),
            min_year = profile.get("min_year"),
        )

    def get_collection_stats(self) -> dict:
        """
        Returns a breakdown of what's in your knowledge base.
        Useful for debugging — tells you how many chunks per subtype.
        """
        total = self.collection.count()

        stats = {"total_chunks": total, "by_subtype": {}}

        for subtype in self.VALID_SUBTYPES:
            try:
                result = self.collection.get(
                    where   = {"subtype_tag": subtype},
                    include = [],   # just count, don't fetch text
                )
                stats["by_subtype"][subtype] = len(result["ids"])
            except Exception:
                stats["by_subtype"][subtype] = 0

        return stats

    def print_retrieval_info(self, chunks: list[Chunk], where: dict = None):
        """Prints a visual summary of retrieved chunks."""
        filter_note = f"  where={json.dumps(where)}" if where else "  (no filter)"
        print(f"\n── Retrieved {len(chunks)} chunks{filter_note}")
        print("─" * 60)
        for i, c in enumerate(chunks, 1):
            filled = int(c.similarity * 20)
            bar    = "█" * filled + "░" * (20 - filled)
            print(f"  {i}. [{bar}] {c.similarity:.3f}  [{c.subtype_tag}] [{c.intervention_tag}]  {c.year}")
            print(f"     PMID:{c.pmid}  {c.title[:55]}{'...' if len(c.title)>55 else ''}")
        print()


# ── PART 3: DEMO WITH MOCK DATA ───────────────────────────────────────────────
# Runs in-memory so you can see filtering logic without needing your real DB.

def run_demo():
    """
    Builds a tiny in-memory ChromaDB, inserts mock PCOS chunks with different
    subtypes and years, then demonstrates every filter combination.
    """
    print("=" * 60)
    print("  Metadata Filtering Demo  (in-memory mock DB)")
    print("=" * 60)

    # ── Build tiny in-memory DB ───────────────────────────────────────────────
    client     = chromadb.Client()   # ephemeral — lives only during this run
    collection = client.get_or_create_collection("demo")

    mock_chunks = [
        # (id, text, subtype, year, pmid)
        ("c1", "Spearmint tea reduces testosterone in HA-PCOS women.",            "HA",           2022, "37000001"),
        ("c2", "Anti-androgen spironolactone effective for hirsutism in HA-PCOS.","HA",           2023, "37000002"),
        ("c3", "Low-GI diet reduces insulin resistance in metabolic PCOS.",       "OB_metabolic", 2023, "37000003"),
        ("c4", "Metformin lowers fasting insulin in obese PCOS patients.",        "OB_metabolic", 2021, "37000004"),
        ("c5", "Inositol improves ovulation in reproductive PCOS.",               "reproductive", 2024, "37000005"),
        ("c6", "IVF outcomes higher in reproductive vs metabolic PCOS subtype.",  "reproductive", 2022, "37000006"),
        ("c7", "PCOS affects 10-15% of women of reproductive age worldwide.",     "general",      2023, "37000007"),
        ("c8", "Lifestyle changes improve quality of life across all PCOS types.","general",      2020, "37000008"),
    ]

    # Insert with tiny fake embeddings (real pipeline uses sentence-transformers)
    # Using simple one-hot-ish vectors just to make the DB work for this demo
    import random
    random.seed(42)
    fake_vectors = [[random.gauss(0, 1) for _ in range(8)] for _ in mock_chunks]

    collection.upsert(
        ids        = [c[0] for c in mock_chunks],
        embeddings = fake_vectors,
        documents  = [c[1] for c in mock_chunks],
        metadatas  = [
            {"subtype_tag": c[2], "year": c[3], "pmid": c[4]}
            for c in mock_chunks
        ],
    )
    print(f"\nInserted {len(mock_chunks)} mock chunks into in-memory DB\n")

    # ── Demo each filter type ─────────────────────────────────────────────────

    def show_filter(description, where):
        """Runs a get() with a filter and prints matching chunks."""
        print(f"Filter: {description}")
        print(f"  where = {json.dumps(where)}")
        result = collection.get(where=where, include=["metadatas", "documents"])
        print(f"  Matched {len(result['ids'])} chunks:")
        for doc, meta in zip(result["documents"], result["metadatas"]):
            print(f"    [{meta['subtype_tag']}] {meta['year']}  {doc[:55]}")
        print()

    # 1. Exact match — single subtype
    show_filter(
        "Exact subtype: HA",
        {"subtype_tag": "HA"}
    )

    # 2. $in — multiple subtypes
    show_filter(
        "$in — HA or OB_metabolic",
        {"subtype_tag": {"$in": ["HA", "OB_metabolic"]}}
    )

    # 3. Year range — recent papers only
    show_filter(
        "Year >= 2023 (recent papers only)",
        {"year": {"$gte": 2023}}
    )

    # 4. $and — subtype + year combined
    show_filter(
        "$and — HA subtype AND year >= 2022",
        {"$and": [
            {"subtype_tag": "HA"},
            {"year": {"$gte": 2022}}
        ]}
    )

    # 5. $ne — exclude general papers
    show_filter(
        "$ne — exclude general subtype",
        {"subtype_tag": {"$ne": "general"}}
    )

    # 6. $or — HA or reproductive (hormonal focus)
    show_filter(
        "$or — HA or reproductive",
        {"$or": [
            {"subtype_tag": "HA"},
            {"subtype_tag": "reproductive"}
        ]}
    )

    print("─" * 60)
    print("✓ All filter patterns demonstrated\n")


# ── PART 4: UNIT TESTS FOR _build_where ──────────────────────────────────────

def run_tests():
    """Tests the _build_where logic without needing a real DB."""
    print("Running _build_where unit tests...")

    # Minimal stub so we can instantiate FilteredRetriever without real deps
    class MockCollection:
        def count(self): return 0

    class MockModel:
        def encode(self, text): return [0.0] * 384

    r = FilteredRetriever(MockCollection(), MockModel())

    tests = [
        # (args, expected_where)
        (dict(subtype="HA"),
         {"subtype_tag": "HA"}),

        (dict(subtypes=["HA", "OB_metabolic"]),
         {"subtype_tag": {"$in": ["HA", "OB_metabolic"]}}),

        (dict(subtypes=["HA"]),             # single item → no $in needed
         {"subtype_tag": "HA"}),

        (dict(subtype="HA", min_year=2022),
         {"$and": [{"subtype_tag": "HA"}, {"year": {"$gte": 2022}}]}),

        (dict(min_year=2020, max_year=2024),
         {"$and": [{"year": {"$gte": 2020}}, {"year": {"$lte": 2024}}]}),

        (dict(subtype=None),                # no filter
         None),

        (dict(subtype="invalid_tag"),       # invalid → no filter
         None),

        (dict(subtypes=["bad1", "bad2"]),   # all invalid → no filter
         None),

        (dict(subtypes=["HA", "bad"]),      # mixed valid/invalid → only valid
         {"subtype_tag": "HA"}),
    ]

    for i, (kwargs, expected) in enumerate(tests, 1):
        result = r._build_where(**kwargs)
        assert result == expected, (
            f"Test {i} FAILED\n"
            f"  kwargs:   {kwargs}\n"
            f"  expected: {expected}\n"
            f"  got:      {result}"
        )
        print(f"  ✓ Test {i}: {kwargs} → {json.dumps(result)}")

    print(f"\n✓ All {len(tests)} tests passed\n")


# ── PART 5: HOW TO PLUG THIS INTO query_pcos_rag_free.py ─────────────────────

INTEGRATION_GUIDE = """
── How to integrate FilteredRetriever into query_pcos_rag_free.py ────────────

BEFORE (in query_pcos_rag_free.py):
    def retrieve(question, model, collection, top_k=5, subtype=None):
        query_vec = model.encode(question).tolist()
        where = {"subtype_tag": subtype} if subtype else None
        results = collection.query(...)
        return [Chunk(...) for ...]

AFTER — replace the function + class with:
    from metadata_filtering import FilteredRetriever

    # In load_resources(), after getting collection:
    retriever = FilteredRetriever(collection, embed_model, top_k=5)

    # In PCOSChat.ask():
    chunks = retriever.retrieve(
        question,
        subtype  = user_profile.get("subtype"),
        min_year = 2020,    # only papers from 2020+
    )

    # Or for multi-subtype queries:
    chunks = retriever.retrieve(
        question,
        subtypes = ["HA", "OB_metabolic"],  # hormonal + metabolic
    )

    # Print what was retrieved:
    retriever.print_retrieval_info(chunks)

    # Check what's in your DB:
    stats = retriever.get_collection_stats()
    print(stats)
    # → {"total_chunks": 153, "by_subtype": {"HA": 40, "OB_metabolic": 38, ...}}
"""


# ── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    try:
        run_tests()
        if DEPS_AVAILABLE:
            run_demo()
        else:
            print("Note: chromadb not installed — skipping live demo.")
            print("      pip install chromadb   to run the demo.\n")
        print(INTEGRATION_GUIDE)
    except Exception:
        traceback.print_exc()
        sys.exit(1)