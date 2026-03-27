"""
Embedding pipeline for the Fitness Evidence Engine.

Reads unembedded chunks from SQLite, generates embeddings with
sentence-transformers, and stores them in ChromaDB.

Usage:
    python -m embeddings.embed_chunks
"""

import sys
from pathlib import Path

from sentence_transformers import SentenceTransformer
from tqdm import tqdm
import chromadb

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from storage.database import get_connection

CHROMA_PATH = str(PROJECT_ROOT / "data" / "chroma")
COLLECTION_NAME = "fitness_evidence"
MODEL_NAME = "all-MiniLM-L6-v2"
BATCH_SIZE = 256


def get_chroma_collection():
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )


def embed_pending_chunks():
    """Embed all chunks not yet in ChromaDB."""
    print(f"Loading model: {MODEL_NAME}")
    model = SentenceTransformer(MODEL_NAME)
    collection = get_chroma_collection()
    conn = get_connection()

    rows = conn.execute(
        "SELECT chunk_id, pmid, chunk_index, chunk_text, section "
        "FROM chunks WHERE embedded = 0"
    ).fetchall()

    if not rows:
        print("No new chunks to embed.")
        conn.close()
        return

    print(f"Embedding {len(rows)} chunks...")

    for start in tqdm(range(0, len(rows), BATCH_SIZE), desc="Batches"):
        batch = rows[start : start + BATCH_SIZE]

        ids = [row["chunk_id"] for row in batch]
        texts = [row["chunk_text"] for row in batch]
        metadatas = [
            {
                "pmid": row["pmid"],
                "section": row["section"] or "full",
                "chunk_index": row["chunk_index"],
            }
            for row in batch
        ]

        embeddings = model.encode(texts, show_progress_bar=False).tolist()

        collection.upsert(
            ids=ids,
            embeddings=embeddings,
            documents=texts,
            metadatas=metadatas,
        )

        # Mark as embedded in SQLite
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE chunks SET embedded = 1 WHERE chunk_id IN ({placeholders})",
            ids,
        )
        conn.commit()

    total = collection.count()
    conn.close()
    print(f"Done. ChromaDB collection '{COLLECTION_NAME}' now has {total} vectors.")


if __name__ == "__main__":
    embed_pending_chunks()
