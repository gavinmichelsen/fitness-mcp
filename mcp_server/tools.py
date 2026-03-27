"""
Tool implementations for the Fitness Evidence MCP server.

Handles ChromaDB searches, SQLite queries, and result formatting.
Model and ChromaDB client are lazy-loaded and cached.
"""

import json
import sys
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from storage.database import get_connection

CHROMA_PATH = str(PROJECT_ROOT / "data" / "chroma")
COLLECTION_NAME = "fitness_evidence"
MODEL_NAME = "all-MiniLM-L6-v2"

# Lazy-loaded singletons
_model = None
_collection = None


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer
        _model = SentenceTransformer(MODEL_NAME)
    return _model


def _get_collection():
    global _collection
    if _collection is None:
        import chromadb
        client = chromadb.PersistentClient(path=CHROMA_PATH)
        _collection = client.get_collection(COLLECTION_NAME)
    return _collection


def search_evidence(
    query: str,
    top_k: int = 10,
    min_evidence_score: float = 0.0,
    pub_types: Optional[list[str]] = None,
    min_year: Optional[int] = None,
) -> str:
    """Semantic search over fitness research papers."""
    model = _get_model()
    collection = _get_collection()

    # Over-fetch to allow post-filtering on SQLite fields
    fetch_k = top_k * 3
    query_embedding = model.encode(query).tolist()

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=fetch_k,
        include=["documents", "metadatas", "distances"],
    )

    if not results["ids"][0]:
        return json.dumps({"results": [], "message": "No matching evidence found."})

    # Collect unique PMIDs and their best chunk matches
    pmid_chunks = {}
    for i, chunk_id in enumerate(results["ids"][0]):
        pmid = results["metadatas"][0][i]["pmid"]
        distance = results["distances"][0][i]
        similarity = 1 - distance  # cosine distance -> similarity

        if pmid not in pmid_chunks or similarity > pmid_chunks[pmid]["similarity"]:
            pmid_chunks[pmid] = {
                "chunk_text": results["documents"][0][i],
                "section": results["metadatas"][0][i].get("section", "full"),
                "similarity": round(similarity, 4),
            }

    # Join with SQLite for full metadata and filtering
    conn = get_connection()
    output = []

    for pmid, chunk_info in pmid_chunks.items():
        row = conn.execute(
            "SELECT pmid, title, journal, pub_year, pub_type, evidence_score, "
            "doi, authors, sample_size, population FROM papers WHERE pmid = ?",
            (pmid,),
        ).fetchone()

        if not row:
            continue

        # Apply filters
        if row["evidence_score"] and row["evidence_score"] < min_evidence_score:
            continue
        if min_year and row["pub_year"] and row["pub_year"] < min_year:
            continue
        if pub_types and row["pub_type"] not in pub_types:
            continue

        output.append({
            "pmid": row["pmid"],
            "title": row["title"],
            "journal": row["journal"],
            "pub_year": row["pub_year"],
            "pub_type": row["pub_type"],
            "evidence_score": row["evidence_score"],
            "sample_size": row["sample_size"],
            "population": row["population"],
            "doi": row["doi"],
            "authors": json.loads(row["authors"]) if row["authors"] else [],
            "matching_text": chunk_info["chunk_text"],
            "section": chunk_info["section"],
            "similarity": chunk_info["similarity"],
        })

    conn.close()

    # Sort by similarity, take top_k
    output.sort(key=lambda x: x["similarity"], reverse=True)
    output = output[:top_k]

    return json.dumps({"results": output, "total": len(output)}, indent=2)


def get_paper(pmid: str) -> str:
    """Get full details for a specific paper by PMID."""
    conn = get_connection()
    row = conn.execute("SELECT * FROM papers WHERE pmid = ?", (pmid,)).fetchone()
    conn.close()

    if not row:
        return json.dumps({"error": f"Paper with PMID {pmid} not found."})

    paper = dict(row)
    # Parse JSON fields
    for field in ("authors", "mesh_terms", "keywords", "topics"):
        if paper.get(field):
            paper[field] = json.loads(paper[field])

    return json.dumps(paper, indent=2)


def filter_papers(
    pub_type: Optional[str] = None,
    min_evidence_score: Optional[float] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    journal: Optional[str] = None,
    population: Optional[str] = None,
    limit: int = 20,
) -> str:
    """Filter papers by structured criteria (no semantic search)."""
    conn = get_connection()

    conditions = []
    params = []

    if pub_type:
        conditions.append("pub_type = ?")
        params.append(pub_type)
    if min_evidence_score is not None:
        conditions.append("evidence_score >= ?")
        params.append(min_evidence_score)
    if min_year:
        conditions.append("pub_year >= ?")
        params.append(min_year)
    if max_year:
        conditions.append("pub_year <= ?")
        params.append(max_year)
    if journal:
        conditions.append("journal LIKE ?")
        params.append(f"%{journal}%")
    if population:
        conditions.append("population = ?")
        params.append(population)

    where = " AND ".join(conditions) if conditions else "1=1"
    params.append(limit)

    rows = conn.execute(
        f"SELECT pmid, title, journal, pub_year, pub_type, evidence_score, "
        f"sample_size, population, doi FROM papers "
        f"WHERE {where} ORDER BY evidence_score DESC LIMIT ?",
        params,
    ).fetchall()

    conn.close()

    papers = [dict(r) for r in rows]
    return json.dumps({"results": papers, "total": len(papers)}, indent=2)


def get_evidence_summary() -> str:
    """Get database statistics and overview."""
    conn = get_connection()

    total_papers = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    total_chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    embedded_chunks = conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE embedded = 1"
    ).fetchone()[0]

    by_type = {}
    for row in conn.execute(
        "SELECT pub_type, COUNT(*) as cnt FROM papers GROUP BY pub_type ORDER BY cnt DESC"
    ):
        by_type[row["pub_type"]] = row["cnt"]

    by_year = {}
    for row in conn.execute(
        "SELECT pub_year, COUNT(*) as cnt FROM papers "
        "WHERE pub_year IS NOT NULL GROUP BY pub_year ORDER BY pub_year DESC LIMIT 15"
    ):
        by_year[str(row["pub_year"])] = row["cnt"]

    top_journals = {}
    for row in conn.execute(
        "SELECT journal, COUNT(*) as cnt FROM papers GROUP BY journal ORDER BY cnt DESC LIMIT 10"
    ):
        top_journals[row["journal"]] = row["cnt"]

    year_range = conn.execute(
        "SELECT MIN(pub_year), MAX(pub_year) FROM papers WHERE pub_year IS NOT NULL"
    ).fetchone()

    conn.close()

    return json.dumps({
        "total_papers": total_papers,
        "total_chunks": total_chunks,
        "embedded_chunks": embedded_chunks,
        "by_publication_type": by_type,
        "by_year": by_year,
        "top_journals": top_journals,
        "year_range": {"min": year_range[0], "max": year_range[1]} if year_range[0] else None,
    }, indent=2)


def search_by_author(author_name: str, limit: int = 20) -> str:
    """Find papers by a specific author."""
    conn = get_connection()

    rows = conn.execute(
        "SELECT pmid, title, journal, pub_year, pub_type, evidence_score, "
        "doi, authors FROM papers WHERE authors LIKE ? "
        "ORDER BY pub_year DESC LIMIT ?",
        (f"%{author_name}%", limit),
    ).fetchall()

    conn.close()

    papers = []
    for r in rows:
        paper = dict(r)
        paper["authors"] = json.loads(paper["authors"]) if paper["authors"] else []
        papers.append(paper)

    return json.dumps({"results": papers, "total": len(papers)}, indent=2)
