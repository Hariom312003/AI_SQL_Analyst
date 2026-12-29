"""Schema-aware retriever backed by ChromaDB.

We compute embeddings ourselves (via the pluggable EmbeddingProvider) and
pass them directly to Chroma's add/query calls, rather than wrapping TF-IDF
as a Chroma EmbeddingFunction. Because the schema corpus is small and only
changes when datasets are added/edited, we rebuild the whole collection
(refit + re-embed + upsert) on every change instead of doing incremental
inserts against a fixed vocabulary -- this keeps the TF-IDF vector space
internally consistent without the complexity of an online vocabulary.
"""
from __future__ import annotations

import threading

import chromadb
from chromadb.config import Settings as ChromaSettings
from loguru import logger

from backend.config import get_settings
from backend.rag.embeddings import get_embedding_provider
from backend.rag.schema_loader import SchemaDocument, load_schema_documents

settings = get_settings()
_COLLECTION_NAME = "schema_knowledge_base"
MAX_TABLES = 5  # the prompt gets every column of at most this many tables
# A rebuild deletes and refills the index; chats running in other threads must not see it half done.
_INDEX_LOCK = threading.RLock()


def _get_client() -> chromadb.ClientAPI:
    return chromadb.PersistentClient(
        path=settings.vector_db_path,
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def rebuild_schema_index(documents: list[SchemaDocument] | None = None) -> int:
    with _INDEX_LOCK:
        return _rebuild(documents)


def _rebuild(documents: list[SchemaDocument] | None) -> int:
    documents = documents if documents is not None else load_schema_documents()
    client = _get_client()
    try:
        client.delete_collection(_COLLECTION_NAME)
    except Exception:
        pass
    collection = client.create_collection(_COLLECTION_NAME, metadata={"hnsw:space": "cosine"})

    if not documents:
        logger.info("Schema index rebuild: no datasets yet, nothing to embed.")
        return 0

    provider = get_embedding_provider()
    texts = [doc.text for doc in documents]
    provider.fit(texts)
    vectors = provider.embed(texts)

    collection.add(
        ids=[doc.id for doc in documents],
        embeddings=vectors.tolist(),
        documents=texts,
        metadatas=[doc.metadata for doc in documents],
    )
    logger.info("Schema index rebuilt with {} documents.", len(documents))
    return len(documents)


def retrieve_schema_context(
    question: str, max_tables: int = MAX_TABLES, dataset_id: str | None = None
) -> list[dict]:
    """`dataset_id` is the dataset the user has selected, if any."""
    with _INDEX_LOCK:
        return _retrieve(question, max_tables, dataset_id)


def _older_copies(hits: list[dict], dataset_id: str | None) -> set[str]:
    """Tables a chat must not see.

    Uploading a file again makes a second table with the same name and columns,
    and a query over both counts every row twice. So one copy is offered: the
    selected one, or else the newest.
    """
    tables: dict[str, dict] = {}
    columns: dict[str, set[str]] = {}
    for hit in hits:
        meta = hit["metadata"]
        if meta["type"] == "table":
            tables[meta["table_name"]] = meta
        else:
            columns.setdefault(meta["table_name"], set()).add(meta["column_name"].lower())

    copies: dict[tuple, list[dict]] = {}
    for name, meta in tables.items():
        same_file = (meta.get("dataset_name", name).lower(), frozenset(columns.get(name, ())))
        copies.setdefault(same_file, []).append(meta)

    hidden: set[str] = set()
    for group in copies.values():
        keep = max(group, key=lambda m: (m.get("dataset_id") == dataset_id, m.get("created_at", "")))
        hidden |= {m["table_name"] for m in group if m is not keep}
    return hidden


def _retrieve(question: str, max_tables: int, dataset_id: str | None) -> list[dict]:
    """Similarity picks the tables; the model then sees all of their columns.

    Keeping only the best-matching column lines left out columns the query
    needed, and the model guessed (unit_price for revenue, made-up join keys).
    """
    client = _get_client()
    provider = get_embedding_provider()

    try:
        collection = client.get_collection(_COLLECTION_NAME)
        if not provider.is_fitted or collection.count() == 0:
            raise ValueError("stale or empty index")
    except Exception:
        rebuild_schema_index()
        collection = client.get_collection(_COLLECTION_NAME)

    if collection.count() == 0:
        return []

    query_vector = provider.embed([question])
    results = collection.query(query_embeddings=query_vector.tolist(), n_results=collection.count())
    hits = [
        {"text": doc, "metadata": meta, "distance": dist}
        for doc, meta, dist in zip(
            results["documents"][0], results["metadatas"][0], results["distances"][0]
        )
    ]

    closest: dict[str, float] = {}
    for hit in hits:
        name = hit["metadata"]["table_name"]
        closest[name] = min(closest.get(name, float("inf")), round(hit["distance"], 6))
    hidden = _older_copies(hits, dataset_id)
    selected = next((hit["metadata"]["table_name"] for hit in hits
                     if dataset_id and hit["metadata"].get("dataset_id") == dataset_id), None)
    tables = sorted((name for name in closest if name not in hidden),
                    key=lambda name: (name != selected, closest[name], name))[:max_tables]

    # TF-IDF often ties, so order by name too: the same question gives the same prompt.
    chosen = [hit for hit in hits if hit["metadata"]["table_name"] in tables]
    chosen.sort(key=lambda hit: (tables.index(hit["metadata"]["table_name"]),
                                 hit["metadata"]["type"] != "table",
                                 hit["metadata"].get("column_name", "")))
    return [
        {**hit, "text": f"{hit['text']} The user has selected this dataset."}
        if hit["metadata"]["type"] == "table" and hit["metadata"]["table_name"] == selected else hit
        for hit in chosen
    ]
