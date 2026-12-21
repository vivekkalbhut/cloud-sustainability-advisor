"""Tool retrieving sustainability methodology benchmarks from the persistent RAG store."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Callable

from pydantic import ValidationError

from sustainability_advisor.data import load_sustainability_benchmarks
from sustainability_advisor.schemas.models import (
    BenchmarkDocumentHit,
    BenchmarkQueryInput,
    BenchmarkSearchResult,
    ToolErrorResponse,
    format_validation_error,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_VALID_CATEGORIES = [
    "methodology",
    "gcp_sustainability",
    "efficiency",
    "architecture",
    "governance",
    "strategy",
]

# Optional hook overridden by Step 4's persistent vector / Vertex AI Search store.
_CUSTOM_SEARCH_BACKEND: Callable[[str, str | None, int], tuple[str, list[dict[str, Any]]]] | None = None


def register_benchmark_search_backend(
    search_fn: Callable[[str, str | None, int], tuple[str, list[dict[str, Any]]]] | None,
) -> None:
    """Attach a persistent vector store or Vertex AI Search retriever at runtime."""
    global _CUSTOM_SEARCH_BACKEND
    _CUSTOM_SEARCH_BACKEND = search_fn


def _tokenize(text: str) -> list[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if len(tok) > 1]


def _default_tfidf_search(
    query: str,
    category: str | None,
    top_k: int,
) -> tuple[str, list[dict[str, Any]]]:
    """Deterministic TF-IDF cosine similarity search over the local benchmark corpus."""
    docs = load_sustainability_benchmarks()
    if category:
        docs = [d for d in docs if d.get("category") == category]

    query_tokens = _tokenize(query)
    if not query_tokens or not docs:
        return "local_corpus_tfidf", []

    doc_texts = [
        f"{d['title']} {' '.join(d.get('tags', []))} {d['content']}" for d in docs
    ]
    doc_tokens = [_tokenize(text) for text in doc_texts]
    total_docs = len(docs)

    # Document frequency for IDF weighting
    df: Counter[str] = Counter()
    for tokens in doc_tokens:
        for unique_tok in set(tokens):
            df[unique_tok] += 1

    def idf(token: str) -> float:
        return math.log((total_docs + 1.0) / (df.get(token, 0) + 1.0)) + 1.0

    q_counts = Counter(query_tokens)
    q_vec = {tok: (cnt / len(query_tokens)) * idf(tok) for tok, cnt in q_counts.items()}
    q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0

    scored: list[tuple[float, dict[str, Any]]] = []
    for doc, tokens in zip(docs, doc_tokens, strict=True):
        if not tokens:
            continue
        d_counts = Counter(tokens)
        d_vec = {tok: (cnt / len(tokens)) * idf(tok) for tok, cnt in d_counts.items()}
        d_norm = math.sqrt(sum(v * v for v in d_vec.values())) or 1.0
        dot = sum(q_vec[tok] * d_vec.get(tok, 0.0) for tok in q_vec)
        score = dot / (q_norm * d_norm)
        if score > 0.0:
            scored.append((score, doc))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    hits = [
        {
            "document_id": doc["id"],
            "title": doc["title"],
            "category": doc["category"],
            "relevance_score": round(score, 4),
            "content": doc["content"],
            "source_url": doc["source_url"],
        }
        for score, doc in scored[:top_k]
    ]
    return "local_corpus_tfidf", hits


def retrieve_sustainability_benchmarks(
    query: str,
    category: str | None = None,
    top_k: int = 3,
) -> dict[str, Any]:
    """Retrieve authoritative public sustainability methodologies and cloud efficiency benchmarks.

    Searches the persistent sustainability knowledge base (local SQLite vector store or
    Google Cloud Vertex AI Search when configured) for GHG Protocol Scope 2/3 guidance,
    Google Cloud 24/7 CFE methodology, PUE/WUE benchmarks, utilization uplift research,
    and ESG disclosure standards.

    Args:
        query: Natural-language search query describing the methodology or benchmark topic
            (minimum 3 characters, e.g., ``"GHG Scope 2 location vs market based"`` or
            ``"hyperscale PUE efficiency and utilization uplift"``).
        category: Optional topic filter. Valid values: ``"methodology"``,
            ``"gcp_sustainability"``, ``"efficiency"``, ``"architecture"``,
            ``"governance"``, or ``"strategy"``.
        top_k: Number of top-ranked benchmark passages to return (``1`` to ``8``, default ``3``).

    Returns:
        A validated ``BenchmarkSearchResult`` dictionary containing matching benchmark passages,
        relevance scores, and public source URLs. Returns a guided ``ToolErrorResponse`` if
        the category is invalid or no matching passages exist.
    """
    tool_name = "retrieve_sustainability_benchmarks"
    normalized_category = category.strip().lower() if category else None
    if normalized_category and normalized_category not in _VALID_CATEGORIES:
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code="INVALID_BENCHMARK_CATEGORY",
            message=f"Unsupported benchmark category '{category}'.",
            invalid_fields=["category"],
            valid_options=_VALID_CATEGORIES,
            recovery_hint=(
                f"Retry with `category` set to one of {_VALID_CATEGORIES}, or omit `category` "
                "to search across all sustainability benchmark categories."
            ),
            retryable=True,
        ).model_dump(mode="json")

    try:
        validated = BenchmarkQueryInput(
            query=query,
            category=normalized_category,
            top_k=top_k,
        )
    except ValidationError as exc:
        return format_validation_error(
            tool_name,
            exc,
            valid_options=_VALID_CATEGORIES,
            custom_hint=(
                "Provide a descriptive sustainability search phrase (at least 3 characters) "
                "such as 'Scope 2 dual reporting' or 'PUE cloud efficiency' and retry."
            ),
        )

    search_fn = _CUSTOM_SEARCH_BACKEND or _default_tfidf_search
    backend_name, raw_hits = search_fn(validated.query, validated.category, validated.top_k)

    if not raw_hits:
        return ToolErrorResponse(
            tool_name=tool_name,
            error_code="NO_BENCHMARKS_FOUND",
            message=f"No sustainability benchmark passages matched query='{validated.query}'.",
            invalid_fields=["query"],
            valid_options=[
                "GHG Protocol Scope 2 dual reporting",
                "Google Cloud CFE low CO2 regions",
                "PUE efficiency on-premises vs hyperscale",
                "Scope 3 embodied server carbon",
                "EU CSRD ESG climate disclosure",
            ],
            recovery_hint=(
                "Broaden the search query using standard sustainability keywords (e.g., 'Scope 2', "
                "'PUE', 'CFE', 'Scope 3', 'CSRD', 'WUE') or omit `category` and retry."
            ),
            retryable=True,
        ).model_dump(mode="json")

    hits = [BenchmarkDocumentHit.model_validate(item) for item in raw_hits]
    return BenchmarkSearchResult(
        backend=backend_name,
        query=validated.query,
        hits=hits,
    ).model_dump(mode="json")
