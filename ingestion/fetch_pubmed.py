"""
PubMed ingestion pipeline for the Fitness Evidence Engine.

Fetches papers from PubMed using seed queries (authors, journals, topics),
extracts metadata, chunks abstracts, and stores everything in SQLite.

Usage:
    python -m ingestion.fetch_pubmed                    # run all seed queries
    python -m ingestion.fetch_pubmed --authors-only     # just author queries
    python -m ingestion.fetch_pubmed --topics-only      # just topic queries
    python -m ingestion.fetch_pubmed --dry-run          # show counts, don't fetch
"""

import json
import os
import sys
import argparse
import time
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from Bio import Entrez

load_dotenv()

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
PROJECT_ROOT = Path(__file__).parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "seed_queries.json"

# Add project root to path so we can import storage
sys.path.insert(0, str(PROJECT_ROOT))
from storage.database import get_connection, init_db


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def load_config() -> dict:
    with open(CONFIG_PATH) as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# Entrez helpers
# ---------------------------------------------------------------------------
def setup_entrez(config: dict):
    """Configure BioPython Entrez with email and optional API key."""
    Entrez.email = config["entrez"]["email"]
    api_key = os.getenv("NCBI_API_KEY") or config["entrez"].get("api_key")
    if api_key:
        Entrez.api_key = api_key
        print(f"Using API key (10 req/sec limit)")
    else:
        print("No API key set (3 req/sec limit). Set NCBI_API_KEY in .env for faster ingestion.")


def search_pubmed(query: str, max_results: int = 500) -> list[str]:
    """Run an esearch query and return list of PMIDs."""
    handle = Entrez.esearch(
        db="pubmed",
        term=query,
        retmax=str(max_results),
        sort="relevance",
        usehistory="y",
    )
    results = Entrez.read(handle)
    handle.close()
    count = int(results["Count"])
    pmids = results["IdList"]
    print(f"  Found {count} results, fetching top {len(pmids)}")
    return pmids


def fetch_papers(pmids: list[str], batch_size: int = 100) -> list[dict]:
    """Fetch full paper records from PubMed in batches."""
    all_papers = []

    for start in range(0, len(pmids), batch_size):
        batch = pmids[start : start + batch_size]
        ids = ",".join(batch)

        handle = Entrez.efetch(db="pubmed", id=ids, retmode="xml")
        results = Entrez.read(handle)
        handle.close()

        for article in results.get("PubmedArticle", []):
            paper = extract_paper_data(article)
            if paper:
                all_papers.append(paper)

        # Be nice to NCBI
        time.sleep(0.35)

    return all_papers


# ---------------------------------------------------------------------------
# Paper data extraction
# ---------------------------------------------------------------------------
def extract_paper_data(article: dict) -> Optional[dict]:
    """Extract structured data from a PubMed XML article record."""
    try:
        medline = article["MedlineCitation"]
        art = medline["Article"]
        pmid = str(medline["PMID"])

        # Title
        title = str(art.get("ArticleTitle", ""))

        # Abstract - join sections if structured
        abstract = ""
        if "Abstract" in art:
            abstract_parts = art["Abstract"].get("AbstractText", [])
            if isinstance(abstract_parts, list):
                sections = []
                for part in abstract_parts:
                    label = getattr(part, "attributes", {}).get("Label", "")
                    text = str(part)
                    if label:
                        sections.append(f"{label}: {text}")
                    else:
                        sections.append(text)
                abstract = "\n\n".join(sections)
            else:
                abstract = str(abstract_parts)

        # Authors
        authors = []
        for author in art.get("AuthorList", []):
            last = author.get("LastName", "")
            initials = author.get("Initials", "")
            if last:
                authors.append(f"{last} {initials}".strip())

        # Journal
        journal_info = art.get("Journal", {})
        journal = str(journal_info.get("Title", ""))

        # Publication date
        pub_date_raw = journal_info.get("JournalIssue", {}).get("PubDate", {})
        pub_year = None
        pub_date = ""
        if "Year" in pub_date_raw:
            pub_year = int(pub_date_raw["Year"])
            month = pub_date_raw.get("Month", "01")
            # Month might be a name like "Jan" - convert
            month_map = {
                "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
                "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
                "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
            }
            if month in month_map:
                month = month_map[month]
            day = pub_date_raw.get("Day", "01")
            pub_date = f"{pub_year}-{month}-{day}"
        elif "MedlineDate" in pub_date_raw:
            # Sometimes dates are like "2020 Jan-Feb"
            date_str = str(pub_date_raw["MedlineDate"])
            parts = date_str.split()
            if parts and parts[0].isdigit():
                pub_year = int(parts[0])
                pub_date = str(pub_year)

        # DOI
        doi = ""
        for eid in art.get("ELocationID", []):
            if getattr(eid, "attributes", {}).get("EIdType") == "doi":
                doi = str(eid)
                break

        # PMC ID (for open-access full text)
        pmc_id = ""
        article_ids = article.get("PubmedData", {}).get("ArticleIdList", [])
        for aid in article_ids:
            if getattr(aid, "attributes", {}).get("IdType") == "pmc":
                pmc_id = str(aid)
                break

        # Publication types
        pub_types = []
        for pt in art.get("PublicationTypeList", []):
            pub_types.append(str(pt))
        pub_type = classify_pub_type(pub_types)

        # MeSH terms
        mesh_terms = []
        for mesh in medline.get("MeshHeadingList", []):
            descriptor = mesh.get("DescriptorName", "")
            if descriptor:
                mesh_terms.append(str(descriptor))

        # Keywords
        keywords = []
        for kw_list in medline.get("KeywordList", []):
            for kw in kw_list:
                keywords.append(str(kw))

        return {
            "pmid": pmid,
            "title": title,
            "abstract": abstract,
            "journal": journal,
            "pub_date": pub_date,
            "pub_year": pub_year,
            "doi": doi,
            "pmc_id": pmc_id,
            "authors": json.dumps(authors),
            "pub_type": pub_type,
            "mesh_terms": json.dumps(mesh_terms),
            "keywords": json.dumps(keywords),
            "sample_size": extract_sample_size(abstract),
            "population": extract_population(abstract, mesh_terms),
            "sex": None,  # hard to extract reliably, can be manual
            "study_design": None,  # same
            "topics": "[]",
            "evidence_score": compute_evidence_score(pub_type, pub_year),
            "source_query": "",
        }

    except Exception as e:
        print(f"  Warning: failed to extract paper: {e}")
        return None


# ---------------------------------------------------------------------------
# Evidence classification helpers
# ---------------------------------------------------------------------------
def classify_pub_type(pub_types: list[str]) -> str:
    """Classify into our evidence hierarchy from PubMed publication types."""
    pub_types_lower = [pt.lower() for pt in pub_types]

    if any("meta-analysis" in pt for pt in pub_types_lower):
        return "meta-analysis"
    if any("systematic review" in pt for pt in pub_types_lower):
        return "systematic_review"
    if any("randomized controlled trial" in pt for pt in pub_types_lower):
        return "rct"
    if any("clinical trial" in pt for pt in pub_types_lower):
        return "clinical_trial"
    if any("review" in pt for pt in pub_types_lower):
        return "narrative_review"
    if any("comparative study" in pt for pt in pub_types_lower):
        return "comparative"
    if any("observational" in pt for pt in pub_types_lower):
        return "observational"
    return "other"


def compute_evidence_score(pub_type: str, pub_year: Optional[int]) -> float:
    """
    Compute a simple evidence quality score (0-1).

    This is a starting heuristic. You'll want to refine this over time
    based on your own judgment about what matters.
    """
    # Base score by study type (evidence hierarchy)
    type_scores = {
        "meta-analysis": 0.95,
        "systematic_review": 0.90,
        "rct": 0.80,
        "clinical_trial": 0.70,
        "comparative": 0.60,
        "narrative_review": 0.50,
        "observational": 0.40,
        "other": 0.30,
    }
    score = type_scores.get(pub_type, 0.30)

    # Recency bonus: newer papers get a small boost (max +0.05)
    if pub_year:
        years_old = 2026 - pub_year
        if years_old <= 2:
            score = min(1.0, score + 0.05)
        elif years_old <= 5:
            score = min(1.0, score + 0.02)

    return round(score, 3)


def extract_sample_size(abstract: str) -> Optional[int]:
    """
    Try to extract sample size from abstract text.
    This is best-effort — catches patterns like 'n = 24' or '30 participants'.
    """
    import re

    if not abstract:
        return None

    # Try common patterns
    patterns = [
        r'[Nn]\s*=\s*(\d+)',
        r'(\d+)\s*(?:participants|subjects|men|women|athletes|individuals|volunteers)',
        r'(?:sample|enrolled|recruited)\s*(?:of\s*)?(\d+)',
    ]

    for pattern in patterns:
        match = re.search(pattern, abstract)
        if match:
            n = int(match.group(1))
            if 5 <= n <= 10000:  # sanity check
                return n

    return None


def extract_population(abstract: str, mesh_terms: list[str]) -> Optional[str]:
    """Try to classify the study population from abstract/MeSH terms."""
    if not abstract:
        return None

    abstract_lower = abstract.lower()
    mesh_lower = [m.lower() for m in mesh_terms]

    # Check for trained status
    trained_terms = ["trained", "resistance-trained", "athletes", "experienced lifters"]
    untrained_terms = ["untrained", "sedentary", "novice", "beginners", "inactive"]
    elderly_terms = ["elderly", "older adults", "aged", "geriatric"]

    for term in trained_terms:
        if term in abstract_lower or any(term in m for m in mesh_lower):
            return "trained"
    for term in untrained_terms:
        if term in abstract_lower or any(term in m for m in mesh_lower):
            return "untrained"
    for term in elderly_terms:
        if term in abstract_lower or any(term in m for m in mesh_lower):
            return "elderly"

    return None


# ---------------------------------------------------------------------------
# Chunking
# ---------------------------------------------------------------------------
def chunk_abstract(pmid: str, abstract: str) -> list[dict]:
    """
    Split abstract into chunks for embedding.

    For structured abstracts (with BACKGROUND/METHODS/RESULTS/CONCLUSIONS),
    each section becomes its own chunk. For unstructured abstracts, we keep
    the whole thing as one chunk (they're usually short enough).
    """
    if not abstract:
        return []

    chunks = []

    # Check if it's a structured abstract (has section labels)
    sections = abstract.split("\n\n")
    if len(sections) > 1:
        for i, section in enumerate(sections):
            # Try to extract section label
            label = "full"
            if ":" in section[:50]:
                label_part = section.split(":", 1)[0].strip().lower()
                if label_part in ("background", "objective", "objectives",
                                   "methods", "results", "conclusions",
                                   "purpose", "design", "setting",
                                   "participants", "measurements",
                                   "significance", "introduction"):
                    label = label_part

            chunks.append({
                "chunk_id": f"{pmid}_chunk_{i}",
                "pmid": pmid,
                "chunk_index": i,
                "chunk_text": section.strip(),
                "section": label,
            })
    else:
        chunks.append({
            "chunk_id": f"{pmid}_chunk_0",
            "pmid": pmid,
            "chunk_index": 0,
            "chunk_text": abstract.strip(),
            "section": "full",
        })

    return chunks


# ---------------------------------------------------------------------------
# Database storage
# ---------------------------------------------------------------------------
def store_papers(papers: list[dict], source_query: str):
    """Store papers and their chunks in SQLite."""
    conn = get_connection()
    new_count = 0
    skip_count = 0

    for paper in papers:
        # Check if we already have this paper
        existing = conn.execute(
            "SELECT pmid FROM papers WHERE pmid = ?", (paper["pmid"],)
        ).fetchone()

        if existing:
            # Update topics list to include this query's topic
            row = conn.execute(
                "SELECT topics, source_query FROM papers WHERE pmid = ?",
                (paper["pmid"],)
            ).fetchone()
            existing_topics = json.loads(row["topics"] or "[]")
            existing_sources = row["source_query"] or ""

            if source_query not in existing_sources:
                new_sources = f"{existing_sources}, {source_query}" if existing_sources else source_query
                conn.execute(
                    "UPDATE papers SET source_query = ? WHERE pmid = ?",
                    (new_sources, paper["pmid"])
                )

            skip_count += 1
            continue

        paper["source_query"] = source_query

        conn.execute("""
            INSERT INTO papers (
                pmid, title, abstract, journal, pub_date, pub_year,
                doi, pmc_id, authors, pub_type, sample_size, population,
                sex, study_design, mesh_terms, keywords, topics,
                evidence_score, source_query
            ) VALUES (
                :pmid, :title, :abstract, :journal, :pub_date, :pub_year,
                :doi, :pmc_id, :authors, :pub_type, :sample_size, :population,
                :sex, :study_design, :mesh_terms, :keywords, :topics,
                :evidence_score, :source_query
            )
        """, paper)

        # Chunk the abstract and store
        chunks = chunk_abstract(paper["pmid"], paper["abstract"])
        for chunk in chunks:
            conn.execute("""
                INSERT OR IGNORE INTO chunks (
                    chunk_id, pmid, chunk_index, chunk_text, section
                ) VALUES (
                    :chunk_id, :pmid, :chunk_index, :chunk_text, :section
                )
            """, chunk)

        new_count += 1

    conn.commit()
    conn.close()
    print(f"  Stored {new_count} new papers, skipped {skip_count} duplicates")


# ---------------------------------------------------------------------------
# Query builders
# ---------------------------------------------------------------------------
def build_author_query(author: str, min_year: int, max_year: int) -> str:
    return f'"{author}"[Author] AND {min_year}:{max_year}[dp]'


def build_journal_query(journal: str, min_year: int, max_year: int) -> str:
    return f'"{journal}"[Journal] AND {min_year}:{max_year}[dp]'


def build_topic_query(topic_query: str, min_year: int, max_year: int) -> str:
    return f'({topic_query}) AND {min_year}:{max_year}[dp]'


# ---------------------------------------------------------------------------
# Main ingestion
# ---------------------------------------------------------------------------
def run_ingestion(
    authors: bool = True,
    journals: bool = False,
    topics: bool = True,
    dry_run: bool = False,
):
    config = load_config()
    setup_entrez(config)
    init_db()

    min_year = config["date_range"]["min_year"]
    max_year = config["date_range"]["max_year"]
    max_results = config["entrez"]["max_results_per_query"]
    batch_size = config["entrez"]["batch_size"]

    total_papers = 0

    # --- Author queries ---
    if authors:
        print("\n=== Author-based queries ===")
        for author in config["seed_authors"]:
            query = build_author_query(author, min_year, max_year)
            print(f"\nSearching: {author}")

            if dry_run:
                pmids = search_pubmed(query, max_results=5)
                continue

            pmids = search_pubmed(query, max_results)
            if pmids:
                papers = fetch_papers(pmids, batch_size)
                store_papers(papers, source_query=f"author:{author}")
                total_papers += len(papers)

    # --- Journal queries (disabled by default - these are large) ---
    if journals:
        print("\n=== Journal-based queries ===")
        for journal in config["seed_journals"]:
            query = build_journal_query(journal, min_year, max_year)
            print(f"\nSearching: {journal}")

            if dry_run:
                pmids = search_pubmed(query, max_results=5)
                continue

            pmids = search_pubmed(query, max_results)
            if pmids:
                papers = fetch_papers(pmids, batch_size)
                store_papers(papers, source_query=f"journal:{journal}")
                total_papers += len(papers)

    # --- Topic queries ---
    if topics:
        print("\n=== Topic-based queries ===")
        for topic in config["seed_topics"]:
            query = build_topic_query(topic["query"], min_year, max_year)
            print(f"\nSearching topic: {topic['name']}")

            if dry_run:
                pmids = search_pubmed(query, max_results=5)
                continue

            pmids = search_pubmed(query, max_results)
            if pmids:
                papers = fetch_papers(pmids, batch_size)
                store_papers(papers, source_query=f"topic:{topic['name']}")
                total_papers += len(papers)

    if not dry_run:
        # Print summary
        conn = get_connection()
        paper_count = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
        chunk_count = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]

        print(f"\n{'='*50}")
        print(f"Ingestion complete!")
        print(f"Total papers in database: {paper_count}")
        print(f"Total chunks: {chunk_count}")

        # Breakdown by type
        print(f"\nBy publication type:")
        for row in conn.execute(
            "SELECT pub_type, COUNT(*) as cnt FROM papers GROUP BY pub_type ORDER BY cnt DESC"
        ):
            print(f"  {row['pub_type']}: {row['cnt']}")

        # Top journals
        print(f"\nTop journals:")
        for row in conn.execute(
            "SELECT journal, COUNT(*) as cnt FROM papers GROUP BY journal ORDER BY cnt DESC LIMIT 10"
        ):
            print(f"  {row['journal']}: {row['cnt']}")

        conn.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch papers from PubMed")
    parser.add_argument("--authors-only", action="store_true", help="Only run author queries")
    parser.add_argument("--topics-only", action="store_true", help="Only run topic queries")
    parser.add_argument("--journals", action="store_true", help="Also run journal queries (large)")
    parser.add_argument("--dry-run", action="store_true", help="Search only, don't fetch/store")
    parser.add_argument("--all", action="store_true", help="Run all query types including journals")
    args = parser.parse_args()

    if args.authors_only:
        run_ingestion(authors=True, journals=False, topics=False, dry_run=args.dry_run)
    elif args.topics_only:
        run_ingestion(authors=False, journals=False, topics=True, dry_run=args.dry_run)
    elif args.all:
        run_ingestion(authors=True, journals=True, topics=True, dry_run=args.dry_run)
    else:
        # Default: authors + topics (not journals, they're huge)
        run_ingestion(authors=True, journals=False, topics=True, dry_run=args.dry_run)
