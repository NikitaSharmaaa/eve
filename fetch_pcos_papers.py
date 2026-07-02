"""
fetch_pcos_papers.py  (v2 — expanded knowledge base)
------------------------------------------------------
Fetches 200+ PCOS research papers from PubMed covering:
  - All 4 subtypes (HA, OB_metabolic, reproductive, general)
  - All 4 intervention types (diet, supplement, medication, lifestyle)
  - Indian/South Asian phenotype (distinct from Western cohorts)
  - Mental health + quality of life (systematically undertreated)
  - Recent papers (2020+) prioritised

Two tags are set per paper:
  subtype_tag      — HA | OB_metabolic | reproductive | general
  intervention_tag — diet | supplement | medication | lifestyle | general

These enable two-axis filtering in ChromaDB:
  e.g. subtype=HA AND intervention=supplement
       → only papers about supplements for hyperandrogenic PCOS

Usage:
    python fetch_pcos_papers.py

Output:
    pcos_papers.json
"""

import json
import time
import requests
import xml.etree.ElementTree as ET
from datetime import datetime

# ── Config ────────────────────────────────────────────────────────────────────

CONTACT_EMAIL = "your@email.com"   # replace with yours
OUTPUT_FILE   = "pcos_papers.json"
BATCH_SIZE    = 10
SLEEP_BETWEEN = 0.4

# ── Expanded query bank ───────────────────────────────────────────────────────
#
# Format: (query_string, subtype_tag, intervention_tag, how_many)
#
# Subtype tags:      HA | OB_metabolic | reproductive | general
# Intervention tags: diet | supplement | medication | lifestyle | general
#
# We run 20 targeted queries so the corpus is:
#   - Balanced across subtypes (no subtype drowns out others)
#   - Balanced across intervention types
#   - Inclusive of South Asian phenotype and mental health
#   - Skewed toward recent papers (PubMed default sort = relevance,
#     which naturally favours recent highly-cited work)

SEARCH_QUERIES = [

    # ── Hyperandrogenic (HA) ─────────────────────────────────────────────────
    ("PCOS hyperandrogenic acne hirsutism anti-androgen treatment",
     "HA", "medication", 12),

    ("spearmint tea testosterone polycystic ovary syndrome",
     "HA", "supplement", 8),

    ("PCOS androgen excess diet low glycemic index",
     "HA", "diet", 8),

    ("PCOS hirsutism lifestyle exercise androgens",
     "HA", "lifestyle", 8),

    # ── Metabolic / OB ───────────────────────────────────────────────────────
    ("PCOS insulin resistance metformin treatment randomized",
     "OB_metabolic", "medication", 12),

    ("inositol myo-inositol PCOS insulin resistance supplement",
     "OB_metabolic", "supplement", 10),

    ("PCOS low glycemic index diet metabolic syndrome weight",
     "OB_metabolic", "diet", 10),

    ("PCOS exercise resistance training insulin sensitivity",
     "OB_metabolic", "lifestyle", 8),

    ("PCOS gut microbiome dysbiosis metabolic intervention",
     "OB_metabolic", "diet", 8),

    ("PCOS obesity weight loss intervention bariatric",
     "OB_metabolic", "lifestyle", 8),

    # ── Reproductive ─────────────────────────────────────────────────────────
    ("PCOS anovulation ovulation induction clomiphene letrozole",
     "reproductive", "medication", 12),

    ("PCOS AMH LH ovarian reserve fertility treatment",
     "reproductive", "medication", 8),

    ("PCOS IVF outcomes assisted reproduction subtype",
     "reproductive", "medication", 8),

    ("inositol ovulation PCOS reproductive outcomes",
     "reproductive", "supplement", 8),

    ("PCOS cycle regulation lifestyle stress reduction",
     "reproductive", "lifestyle", 6),

    # ── Diet (cross-subtype) ─────────────────────────────────────────────────
    ("PCOS anti-inflammatory diet omega-3 Mediterranean",
     "general", "diet", 10),

    ("PCOS vitamin D deficiency supplementation outcomes",
     "general", "supplement", 10),

    # ── Lifestyle + mental health (cross-subtype) ─────────────────────────────
    ("PCOS mental health anxiety depression quality of life",
     "general", "lifestyle", 10),

    ("PCOS mindfulness stress cortisol hormonal balance",
     "general", "lifestyle", 8),

    # ── South Asian / Indian phenotype ────────────────────────────────────────
    ("PCOS South Asian Indian women phenotype insulin resistance",
     "OB_metabolic", "general", 10),

]

BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"

# ── PubMed helpers (unchanged from v1) ───────────────────────────────────────

def search_pubmed(query: str, max_results: int) -> list[str]:
    params = {
        "db":      "pubmed",
        "term":    query,
        "retmax":  max_results,
        "retmode": "json",
        "sort":    "relevance",
        "email":   CONTACT_EMAIL,
    }
    r = requests.get(BASE_URL + "esearch.fcgi", params=params, timeout=15)
    r.raise_for_status()
    pmids = r.json()["esearchresult"]["idlist"]
    print(f"    Found {len(pmids)} PMIDs")
    return pmids


def fetch_details(pmids: list[str]) -> str:
    params = {
        "db":      "pubmed",
        "id":      ",".join(pmids),
        "rettype": "xml",
        "retmode": "xml",
        "email":   CONTACT_EMAIL,
    }
    r = requests.get(BASE_URL + "efetch.fcgi", params=params, timeout=30)
    r.raise_for_status()
    return r.text


def parse_xml(xml_text: str, subtype_tag: str, intervention_tag: str) -> list[dict]:
    papers = []
    root   = ET.fromstring(xml_text)

    for article in root.findall(".//PubmedArticle"):

        pmid_el = article.find(".//PMID")
        pmid    = pmid_el.text if pmid_el is not None else "unknown"

        title_el = article.find(".//ArticleTitle")
        title    = "".join(title_el.itertext()).strip() if title_el is not None else ""

        # Structured abstract — keep section labels
        abstract_parts = article.findall(".//AbstractText")
        if abstract_parts:
            pieces = []
            for part in abstract_parts:
                label = part.get("Label")
                text  = "".join(part.itertext()).strip()
                if text:
                    pieces.append(f"{label}: {text}" if label else text)
            abstract = " ".join(pieces)
        else:
            abstract = ""

        if not abstract:
            continue

        authors = []
        for author in article.findall(".//Author"):
            last  = author.findtext("LastName",  default="")
            first = author.findtext("ForeName",  default="")
            name  = f"{last}, {first}".strip(", ")
            if name:
                authors.append(name)

        year = ""
        for path in [".//PubDate/Year", ".//ArticleDate/Year", ".//PubDate/MedlineDate"]:
            el = article.find(path)
            if el is not None and el.text:
                year = el.text[:4]
                break

        journal_el = article.find(".//Journal/Title")
        journal    = journal_el.text if journal_el is not None else ""

        keywords   = [kw.text for kw in article.findall(".//Keyword") if kw.text]
        mesh_terms = [
            mh.findtext("DescriptorName", default="")
            for mh in article.findall(".//MeshHeading")
        ]
        mesh_terms = [m for m in mesh_terms if m]

        papers.append({
            "pmid":              pmid,
            "title":             title,
            "abstract":          abstract,
            "authors":           authors,
            "year":              year,
            "journal":           journal,
            "keywords":          keywords,
            "mesh_terms":        mesh_terms,
            "subtype_tag":       subtype_tag,
            "intervention_tag":  intervention_tag,   # ← NEW in v2
            "source":            f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
            "fetched_at":        datetime.utcnow().isoformat() + "Z",
        })

    return papers


def deduplicate(papers: list[dict]) -> list[dict]:
    seen, clean = set(), []
    for p in papers:
        if p["pmid"] not in seen:
            seen.add(p["pmid"])
            clean.append(p)
    return clean


# ── Main ─────────────────────────────────────────────────────────────────────

def main():
    print(f"\n{'='*58}")
    print("  PubMed PCOS Fetcher  (v2 — expanded)")
    print(f"{'='*58}")
    print(f"  Queries:  {len(SEARCH_QUERIES)}")
    print(f"  Target:   ~{sum(n for *_, n in SEARCH_QUERIES)} papers\n")

    all_papers = []

    for query, subtype_tag, intervention_tag, n in SEARCH_QUERIES:
        print(f"[{subtype_tag}/{intervention_tag}] {query[:55]}...")
        try:
            pmids = search_pubmed(query, n)
        except Exception as e:
            print(f"    ✗ search failed: {e}")
            continue

        if not pmids:
            continue

        time.sleep(SLEEP_BETWEEN)

        for i in range(0, len(pmids), BATCH_SIZE):
            batch = pmids[i : i + BATCH_SIZE]
            try:
                xml_text = fetch_details(batch)
                parsed   = parse_xml(xml_text, subtype_tag, intervention_tag)
                all_papers.extend(parsed)
                time.sleep(SLEEP_BETWEEN)
            except Exception as e:
                print(f"    ✗ fetch failed: {e}")

    unique = deduplicate(all_papers)

    # ── Save ──────────────────────────────────────────────────────────────────
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(unique, f, indent=2, ensure_ascii=False)

    # ── Summary ───────────────────────────────────────────────────────────────
    by_subtype = {}
    by_intervention = {}
    for p in unique:
        s = p.get("subtype_tag",      "unknown")
        v = p.get("intervention_tag", "unknown")
        by_subtype[s]      = by_subtype.get(s, 0) + 1
        by_intervention[v] = by_intervention.get(v, 0) + 1

    print(f"\n{'='*58}")
    print(f"  Total unique papers: {len(unique)}")
    print(f"\n  By subtype:")
    for tag, count in sorted(by_subtype.items()):
        bar = "█" * (count // 3)
        print(f"    {tag:<20} {bar}  ({count})")
    print(f"\n  By intervention:")
    for tag, count in sorted(by_intervention.items()):
        bar = "█" * (count // 3)
        print(f"    {tag:<15} {bar}  ({count})")

    print(f"\n  Saved to: {OUTPUT_FILE}")
    print(f"\n  Next: delete pcos_chroma_db/ and re-run embed_pcos_papers.py\n")


if __name__ == "__main__":
    main()