"""Persistent sustainability benchmark vector/RAG store with Vertex AI Search adapter.

Provides reliable knowledge retrieval across turns and sessions:
- Local persistent mode (`BENCHMARK_BACKEND=local_vector`): Indexes sustainability
  methodology documents and sparse TF-IDF vectors into a persistent SQLite database
  (`benchmarks.db`) with cosine-similarity search.
- GCP production mode (`BENCHMARK_BACKEND=vertex_ai_search`): Queries a Google Cloud
  Vertex AI Search (Discovery Engine) datastore, falling back seamlessly to the local
  persistent store if the cloud endpoint is unreachable.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from sustainability_advisor.config.settings import AppSettings, get_settings
from sustainability_advisor.data import load_sustainability_benchmarks
from sustainability_advisor.observability.logging import get_logger
from sustainability_advisor.observability.tracing import traced_span

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_logger = get_logger("sustainability_advisor.memory.benchmark_store")


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1]


class PersistentBenchmarkStore:
    """Persistent SQLite vector store + optional Google Cloud Vertex AI Search client."""

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        db_path: Path | None = None,
        vertex_client: Any | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._db_path = db_path or (self._settings.memory_db_path.parent / "benchmarks.db")
        self._vertex_client = vertex_client
        self._init_db()
        self._seed_if_empty()

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS benchmark_documents (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    content TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    tf_vector_json TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _seed_if_empty(self) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM benchmark_documents").fetchone()[0]
        if count == 0:
            for doc in load_sustainability_benchmarks():
                self.upsert_document(doc)
            _logger.info(
                "benchmark_store_seeded",
                document_count=len(load_sustainability_benchmarks()),
                db_path=str(self._db_path),
            )

    def upsert_document(self, doc: dict[str, Any]) -> None:
        """Persist a benchmark document and its precomputed term-frequency vector."""
        tags = list(doc.get("tags", []))
        combined = f"{doc['title']} {' '.join(tags)} {doc['content']}"
        tokens = _tokenize(combined)
        counts = Counter(tokens)
        total = float(len(tokens) or 1)
        tf_vector = {tok: cnt / total for tok, cnt in counts.items()}

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO benchmark_documents
                    (id, title, category, tags_json, content, source_url, tf_vector_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    category=excluded.category,
                    tags_json=excluded.tags_json,
                    content=excluded.content,
                    source_url=excluded.source_url,
                    tf_vector_json=excluded.tf_vector_json
                """,
                (
                    str(doc["id"]),
                    str(doc["title"]),
                    str(doc["category"]),
                    json.dumps(tags),
                    str(doc["content"]),
                    str(doc["source_url"]),
                    json.dumps(tf_vector),
                ),
            )
            conn.commit()

    def _search_vertex_ai(
        self,
        query: str,
        category: str | None,
        top_k: int,
    ) -> list[dict[str, Any]] | None:
        """Query Google Cloud Vertex AI Search (Discovery Engine) when configured."""
        if (
            self._settings.benchmark_backend != "vertex_ai_search"
            or not self._settings.gcp_project_id
            or not self._settings.vertex_ai_search_datastore_id
        ):
            return None

        try:
            if self._vertex_client is None:
                from google.cloud import discoveryengine_v1

                self._vertex_client = discoveryengine_v1.SearchServiceClient()

            serving_config = (
                f"projects/{self._settings.gcp_project_id}/locations/global/collections/"
                f"default_collection/dataStores/{self._settings.vertex_ai_search_datastore_id}/"
                "servingConfigs/default_search"
            )
            request_payload: dict[str, Any] = {
                "serving_config": serving_config,
                "query": query,
                "page_size": top_k,
            }
            if category:
                request_payload["filter"] = f'category: ANY("{category}")'

            response = self._vertex_client.search(request=request_payload)
            hits: list[dict[str, Any]] = []
            for rank, result in enumerate(response, start=1):
                struct_data = dict(getattr(result.document, "struct_data", {}) or {})
                hits.append(
                    {
                        "document_id": str(getattr(result.document, "id", f"vertex-doc-{rank}")),
                        "title": str(struct_data.get("title", "Sustainability Benchmark")),
                        "category": str(struct_data.get("category", category or "methodology")),
                        "relevance_score": round(max(0.1, 1.0 - (rank - 1) * 0.1), 4),
                        "content": str(struct_data.get("content", "")),
                        "source_url": str(
                            struct_data.get("source_url", "https://cloud.google.com/sustainability")
                        ),
                    }
                )
            return hits
        except Exception as exc:  # noqa: BLE001
            _logger.warning(
                "vertex_ai_search_fallback",
                error_type=type(exc).__name__,
                note="Falling back to local persistent SQLite benchmark vector store.",
            )
            return None

    def _search_local_sqlite(
        self,
        query: str,
        category: str | None,
        top_k: int,
    ) -> list[dict[str, Any]]:
        """Cosine-similarity TF-IDF search over persisted SQLite document vectors."""
        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM benchmark_documents WHERE category = ?",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM benchmark_documents").fetchall()

        if not rows:
            return []

        parsed_rows = [(row, json.loads(row["tf_vector_json"])) for row in rows]
        total_docs = len(parsed_rows)

        df: Counter[str] = Counter()
        for _, tf_vec in parsed_rows:
            for tok in tf_vec:
                df[tok] += 1

        def idf(tok: str) -> float:
            return math.log((total_docs + 1.0) / (df.get(tok, 0) + 1.0)) + 1.0

        q_counts = Counter(query_tokens)
        q_vec = {tok: (cnt / len(query_tokens)) * idf(tok) for tok, cnt in q_counts.items()}
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

        scored: list[tuple[float, sqlite3.Row]] = []
        for row, tf_vec in parsed_rows:
            d_vec = {tok: tf * idf(tok) for tok, tf in tf_vec.items()}
            d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
            dot = sum(q_vec[tok] * d_vec.get(tok, 0.0) for tok in q_vec)
            score = dot / (q_norm * d_norm)
            if score > 0.0:
                scored.append((score, row))

        scored.sort(key=lambda item: item[0], reverse=True)
        return [
            {
                "document_id": str(row["id"]),
                "title": str(row["title"]),
                "category": str(row["category"]),
                "relevance_score": round(score, 4),
                "content": str(row["content"]),
                "source_url": str(row["source_url"]),
            }
            for score, row in scored[:top_k]
        ]

    def search(
        self,
        query: str,
        category: str | None = None,
        top_k: int = 3,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Search persistent sustainability benchmarks and return `(backend_name, hits)`."""
        with traced_span(
            "rag.benchmark_search",
            attributes={"rag.category": category or "all", "rag.top_k": top_k},
        ):
            vertex_hits = self._search_vertex_ai(query, category, top_k)
            if vertex_hits is not None:
                return "vertex_ai_search", vertex_hits
            return "persistent_sqlite_vector", self._search_local_sqlite(query, category, top_k)
