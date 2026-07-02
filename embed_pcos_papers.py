"""
embed_pcos_papers.py  (ChromaDB 1.x compatible)
-------------------------------------------------
Takes pcos_papers.json → chunks → embeds → stores in ChromaDB.

Fixed for ChromaDB 1.5.x which changed:
  - Settings import path removed
  - Collection metadata format for HNSW
  - upsert() metadatas field validation (no None values allowed)
"""

import json
import re
import sys
import time
import traceback
from pathlib import Path

# ── Step 0: Validate imports loudly ──────────────────────────────────────────
print("Loading libraries...")

try:
    from sentence_transformers import SentenceTransformer
    print("  ✓ sentence_transformers")
except ImportError:
    print("  ✗ sentence_transformers not found.")
    print("    Run: pip install sentence-transformers")
    sys.exit(1)

try:
    import chromadb
    print(f"  ✓ chromadb {chromadb.__version__}")
    CHROMA_MAJOR = int(chromadb.__version__.split(".")[0])
except ImportError:
    print("  ✗ chromadb not found.")
    print("    Run: pip install chromadb")
    sys.exit(1)

# ── Config ────────────────────────────────────────────────────────────────────

INPUT_FILE      = "pcos_papers.json"
CHROMA_DIR      = "./pcos_chroma_db"
COLLECTION_NAME = "pcos_research"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
CHUNK_SIZE      = 400
CHUNK_OVERLAP   = 80

# ── Cleaning ──────────────────────────────────────────────────────────────────

def clean_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = text.replace("\u2019", "'").replace("\u2013", "-").replace("\u2014", " - ")
    return text.strip()

# ── Chunking ──────────────────────────────────────────────────────────────────

def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    chunks, start = [], 0
    text = text.strip()
    while start < len(text):
        chunk = text[start : start + size].strip()
        if chunk:
            chunks.append(chunk)
        start += size - overlap
    return chunks

def chunk_paper(paper: dict) -> list[dict]:
    title    = clean_text(paper.get("title",    ""))
    abstract = clean_text(paper.get("abstract", ""))
    if not abstract:
        return []

    full_text   = f"Title: {title}\n\nAbstract: {abstract}"
    text_chunks = chunk_text(full_text, CHUNK_SIZE, CHUNK_OVERLAP)

    result = []
    for i, text in enumerate(text_chunks):
        # ── IMPORTANT for ChromaDB 1.x ────────────────────────────────────────
        # Metadata values must ALL be str, int, float, or bool.
        # No None, no lists, no dicts. Coerce everything to string.
        # Safely handle None for list fields before joining
        authors_list  = paper.get("authors")  or []
        keywords_list = paper.get("keywords") or []
        result.append({
            "text":     text,
            "chunk_id": f"{paper['pmid']}_chunk_{i}",
            "metadata": {
                "pmid":             str(paper.get("pmid",             "") or ""),
                "title":            str(title or ""),
                "authors":          str("; ".join(authors_list[:5])   or ""),
                # year stored as int so $gte/$lte filters work in ChromaDB 1.x
                # PubMed sometimes returns "2024 Jan-Feb" — take first 4 chars
                "year":             int((str(paper.get("year") or "0")[:4]) or 0),
                "journal":          str(paper.get("journal",          "") or ""),
                "subtype_tag":      str(paper.get("subtype_tag",      "general") or "general"),
                "intervention_tag": str(paper.get("intervention_tag", "general") or "general"),
                "source":           str(paper.get("source",           "") or ""),
                "chunk_index":      int(i),
                "total_chunks":     int(len(text_chunks)),
                "keywords":         str(", ".join(keywords_list[:10]) or ""),
            },
        })
    return result

# ── ChromaDB setup (1.x compatible) ──────────────────────────────────────────

def setup_chroma():
    print(f"\nSetting up ChromaDB at: {CHROMA_DIR}")
    print(f"  ChromaDB version: {chromadb.__version__}")

    # ChromaDB 1.x — PersistentClient is the only client you need
    client = chromadb.PersistentClient(path=CHROMA_DIR)

    # In 1.x, HNSW config goes in collection metadata differently
    # Safe approach: don't set hnsw:space, let it default (cosine is default in 1.x)
    collection = client.get_or_create_collection(name=COLLECTION_NAME)

    print(f"  Collection '{COLLECTION_NAME}' has {collection.count()} existing chunks")
    return client, collection

# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    print(f"\n{'='*55}")
    print("  PCOS RAG — Chunk → Embed → Store")
    print(f"{'='*55}\n")

    # 1. Load papers
    if not Path(INPUT_FILE).exists():
        print(f"✗ {INPUT_FILE} not found. Run fetch_pcos_papers.py first.")
        sys.exit(1)

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        papers = json.load(f)
    print(f"✓ Loaded {len(papers)} papers from {INPUT_FILE}")

    # 2. Chunk
    all_chunks = []
    skipped    = 0
    for paper in papers:
        chunks = chunk_paper(paper)
        if chunks:
            all_chunks.extend(chunks)
        else:
            skipped += 1

    print(f"✓ Created {len(all_chunks)} chunks ({skipped} papers skipped — no abstract)")
    print(f"  Avg chunks/paper: {len(all_chunks) / max(len(papers) - skipped, 1):.1f}")

    # 3. Load embedding model
    print(f"\nLoading embedding model: {EMBEDDING_MODEL}")
    print("  (First run downloads ~90MB — subsequent runs use cache)")
    model = SentenceTransformer(EMBEDDING_MODEL)
    dim   = model.get_sentence_embedding_dimension()
    print(f"  ✓ Model loaded. Vector dimensions: {dim}")

    # 4. Embed
    print(f"\nEmbedding {len(all_chunks)} chunks...")
    t0      = time.time()
    texts   = [c["text"] for c in all_chunks]
    vectors = model.encode(
        texts,
        batch_size        = 32,
        show_progress_bar = True,
        convert_to_numpy  = True,
    ).tolist()
    print(f"  ✓ Done in {time.time() - t0:.1f}s")

    # 5. Store in ChromaDB
    client, collection = setup_chroma()

    BATCH = 100
    total  = len(all_chunks)
    stored = 0
    print(f"\nStoring {total} chunks in ChromaDB...")

    for i in range(0, total, BATCH):
        batch_c = all_chunks[i : i + BATCH]
        batch_v = vectors[i  : i + BATCH]

        collection.upsert(
            ids        = [c["chunk_id"]  for c in batch_c],
            embeddings = batch_v,
            documents  = [c["text"]      for c in batch_c],
            metadatas  = [c["metadata"]  for c in batch_c],
        )
        stored += len(batch_c)
        print(f"  {stored}/{total} stored...")

    final_count = collection.count()
    print(f"\n✓ ChromaDB now has {final_count} chunks total")

    # 6. Sanity-check query
    print("\n── Sanity check ────────────────────────────────────────")
    test_q      = "What diet helps with insulin resistance in PCOS?"
    test_vec    = model.encode(test_q).tolist()
    results     = collection.query(
        query_embeddings = [test_vec],
        n_results        = 3,
        include          = ["documents", "metadatas", "distances"],
    )
    print(f"Query: '{test_q}'")
    for j, (doc, meta, dist) in enumerate(zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    )):
        sim = 1 - dist
        print(f"\n  Result {j+1}  (similarity: {sim:.3f})")
        print(f"  PMID: {meta['pmid']}  Year: {meta['year']}")
        print(f"  Subtype: {meta['subtype_tag']}  Intervention: {meta['intervention_tag']}")
        print(f"  {doc[:120]}...")

    # 7. Report
    subtype_counts      = {}
    intervention_counts = {}
    for c in all_chunks:
        s = c["metadata"]["subtype_tag"]
        v = c["metadata"]["intervention_tag"]
        subtype_counts[s]      = subtype_counts.get(s, 0) + 1
        intervention_counts[v] = intervention_counts.get(v, 0) + 1

    print("\n── Knowledge base summary ──────────────────────────────")
    print(f"  Papers:  {len(papers)}")
    print(f"  Chunks:  {len(all_chunks)}")
    print(f"\n  By subtype:")
    for tag, count in sorted(subtype_counts.items()):
        bar = "█" * (count // 5)
        print(f"    {tag:20s} {bar}  {count}")
    print(f"\n  By intervention:")
    for tag, count in sorted(intervention_counts.items()):
        bar = "█" * (count // 5)
        print(f"    {tag:15s} {bar}  {count}")

    with open("chunking_report.json", "w") as f:
        json.dump({
            "total_papers":    len(papers),
            "total_chunks":    len(all_chunks),
            "by_subtype":      subtype_counts,
            "by_intervention": intervention_counts,
            "chroma_dir":      CHROMA_DIR,
            "model":           EMBEDDING_MODEL,
        }, f, indent=2)

    print(f"\n✓ Done. Knowledge base ready at: {CHROMA_DIR}/")
    print("  Next step: python eve.py\n")

if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("\n✗ Script crashed. Full error:")
        traceback.print_exc()
        sys.exit(1)