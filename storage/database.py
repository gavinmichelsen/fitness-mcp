"""
Database schema for the fitness evidence engine.
Stores paper metadata and evidence quality scores.
"""

import sqlite3
import sys
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "data" / "papers.db"


def get_connection() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    conn = get_connection()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS papers (
            pmid            TEXT PRIMARY KEY,
            title           TEXT NOT NULL,
            abstract        TEXT,
            journal         TEXT,
            pub_date        TEXT,       -- ISO format YYYY-MM-DD or YYYY-MM or YYYY
            pub_year        INTEGER,
            doi             TEXT,
            pmc_id          TEXT,       -- PubMed Central ID if open-access

            -- Authors stored as JSON array of strings
            authors         TEXT,       -- '["Schoenfeld BJ", "Krieger JW"]'

            -- Evidence quality metadata
            pub_type        TEXT,       -- meta-analysis, rct, review, observational, etc.
            sample_size     INTEGER,    -- extracted from abstract when possible
            population      TEXT,       -- trained, untrained, elderly, mixed, etc.
            sex             TEXT,       -- male, female, mixed, not_reported
            study_design    TEXT,       -- crossover, parallel, single-arm, etc.

            -- Classification
            mesh_terms      TEXT,       -- JSON array of MeSH terms
            keywords        TEXT,       -- JSON array of author keywords
            topics          TEXT,       -- JSON array: which seed topics matched

            -- Evidence quality score (computed)
            evidence_score  REAL,       -- 0-1 composite score

            -- Housekeeping
            ingested_at     TEXT DEFAULT (datetime('now')),
            source_query    TEXT        -- which seed query found this paper
        );

        CREATE TABLE IF NOT EXISTS chunks (
            chunk_id        TEXT PRIMARY KEY,  -- pmid_chunk_N
            pmid            TEXT NOT NULL REFERENCES papers(pmid),
            chunk_index     INTEGER NOT NULL,
            chunk_text      TEXT NOT NULL,
            section         TEXT,              -- background, methods, results, conclusions, full
            embedded        INTEGER DEFAULT 0, -- 1 once added to vector store

            UNIQUE(pmid, chunk_index)
        );

        CREATE INDEX IF NOT EXISTS idx_papers_pub_year ON papers(pub_year);
        CREATE INDEX IF NOT EXISTS idx_papers_pub_type ON papers(pub_type);
        CREATE INDEX IF NOT EXISTS idx_papers_journal ON papers(journal);
        CREATE INDEX IF NOT EXISTS idx_papers_evidence_score ON papers(evidence_score);
        CREATE INDEX IF NOT EXISTS idx_chunks_pmid ON chunks(pmid);
        CREATE INDEX IF NOT EXISTS idx_chunks_embedded ON chunks(embedded);
    """)
    conn.commit()
    conn.close()
    print(f"Database initialized at {DB_PATH}", file=sys.stderr)


if __name__ == "__main__":
    init_db()
