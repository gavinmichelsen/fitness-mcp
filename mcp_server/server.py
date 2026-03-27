"""
MCP server for the Fitness Evidence Engine.

Exposes tools for searching and querying peer-reviewed
exercise science and nutrition research.

Usage:
    python -m mcp_server.server
"""

from typing import Optional

from mcp.server.fastmcp import FastMCP

from mcp_server.tools import (
    search_evidence,
    get_paper,
    filter_papers,
    get_evidence_summary,
    search_by_author,
)

mcp = FastMCP("fitness-evidence")


@mcp.tool()
def search_fitness_evidence(
    query: str,
    top_k: int = 10,
    min_evidence_score: float = 0.0,
    pub_types: Optional[list[str]] = None,
    min_year: Optional[int] = None,
) -> str:
    """Search peer-reviewed fitness and nutrition research using natural language.

    Uses semantic search over paper abstracts from PubMed. Results include
    evidence quality scores based on study type (meta-analysis > systematic
    review > RCT > clinical trial > observational).

    Args:
        query: Natural language search query (e.g. "optimal protein intake for muscle growth")
        top_k: Number of results to return (default 10)
        min_evidence_score: Minimum evidence quality score 0-1 (default 0.0)
        pub_types: Filter to specific types: meta-analysis, systematic_review, rct, clinical_trial, narrative_review, observational, comparative, other
        min_year: Only include papers published on or after this year
    """
    return search_evidence(query, top_k, min_evidence_score, pub_types, min_year)


@mcp.tool()
def get_fitness_paper(pmid: str) -> str:
    """Get full details for a specific research paper by its PubMed ID (PMID).

    Returns title, abstract, authors, journal, publication type, evidence score,
    MeSH terms, keywords, sample size, and population info.

    Args:
        pmid: The PubMed ID of the paper (e.g. "33427826")
    """
    return get_paper(pmid)


@mcp.tool()
def filter_fitness_papers(
    pub_type: Optional[str] = None,
    min_evidence_score: Optional[float] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    journal: Optional[str] = None,
    population: Optional[str] = None,
    limit: int = 20,
) -> str:
    """Filter research papers by structured criteria without semantic search.

    Useful for finding papers by specific study type, quality threshold,
    date range, journal, or study population.

    Args:
        pub_type: Filter by type: meta-analysis, systematic_review, rct, clinical_trial, narrative_review, observational, comparative, other
        min_evidence_score: Minimum evidence quality score (0-1)
        min_year: Papers published on or after this year
        max_year: Papers published on or before this year
        journal: Journal name (partial match)
        population: Study population: trained, untrained, elderly
        limit: Max results to return (default 20)
    """
    return filter_papers(pub_type, min_evidence_score, min_year, max_year, journal, population, limit)


@mcp.tool()
def get_fitness_evidence_summary() -> str:
    """Get an overview of the fitness evidence database.

    Returns total paper and chunk counts, breakdown by publication type,
    papers per year, top journals, and year range covered.
    """
    return get_evidence_summary()


@mcp.tool()
def search_fitness_author(author_name: str, limit: int = 20) -> str:
    """Find research papers by a specific author.

    Args:
        author_name: Author name to search for (e.g. "Schoenfeld BJ")
        limit: Max results to return (default 20)
    """
    return search_by_author(author_name, limit)


def main():
    mcp.run()


if __name__ == "__main__":
    main()
