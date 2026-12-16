"""Evaluation scorers for summarization quality and story clustering."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from newsdigest.llm.client import LLMClient, SummaryGenerationError
from newsdigest.llm.embeddings import EmbeddingClient, build_embedding_text
from newsdigest.llm.schemas import ArticleInput, SummaryOutput
from newsdigest.pipeline.cluster import cosine_similarity

DATASETS_DIR = Path(__file__).parent / "datasets"


@dataclass(slots=True)
class SummaryEvalCase:
    """One labeled row from summaries_v1.jsonl."""

    id: str
    split: str
    category: str
    title: str
    source_name: str
    published_at: str
    text: str
    expected_status: str
    key_facts: list[str]


@dataclass(slots=True)
class ClusteringPair:
    """One labeled story pair from clustering_pairs_v1.jsonl."""

    id: str
    same_story: bool
    title_a: str
    text_a: str
    title_b: str
    text_b: str
    split: str = "dev"


@dataclass(slots=True)
class ArchiveQACase:
    """One labeled Archive Q&A evaluation question from archive_qa_v1.jsonl."""

    id: str
    answerable: bool
    question: str
    expected_source_id: str | None
    expected_keywords: list[str]


def load_summary_dataset(
    path: Path | None = None,
    split: str = "all",
    limit: int | None = None,
) -> list[SummaryEvalCase]:
    """Load golden summary evaluation cases filtered by split ('dev', 'held_out', or 'all')."""
    target = path or (DATASETS_DIR / "summaries_v1.jsonl")
    cases: list[SummaryEvalCase] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw: dict[str, Any] = json.loads(line)
        if split != "all" and raw.get("split") != split:
            continue
        cases.append(
            SummaryEvalCase(
                id=str(raw["id"]),
                split=str(raw["split"]),
                category=str(raw["category"]),
                title=str(raw["title"]),
                source_name=str(raw["source_name"]),
                published_at=str(raw["published_at"]),
                text=str(raw["text"]),
                expected_status=str(raw["expected_status"]),
                key_facts=[str(f) for f in raw.get("key_facts", [])],
            )
        )
    return cases[:limit] if limit is not None else cases


def load_clustering_pairs(
    path: Path | None = None,
    split: str = "all",
    limit: int | None = None,
) -> list[ClusteringPair]:
    """Load hand-labeled story pairs filtered by split ('dev', 'held_out', or 'all')."""
    target = path or (DATASETS_DIR / "clustering_pairs_v1.jsonl")
    pairs: list[ClusteringPair] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw: dict[str, Any] = json.loads(line)
        pair_split = str(raw.get("split", "dev"))
        if split != "all" and pair_split != split:
            continue
        pairs.append(
            ClusteringPair(
                id=str(raw["id"]),
                same_story=bool(raw["same_story"]),
                title_a=str(raw["title_a"]),
                text_a=str(raw["text_a"]),
                title_b=str(raw["title_b"]),
                text_b=str(raw["text_b"]),
                split=pair_split,
            )
        )
    return pairs[:limit] if limit is not None else pairs


def load_archive_qa_dataset(
    path: Path | None = None,
    limit: int | None = None,
) -> list[ArchiveQACase]:
    """Load the 30-question Archive Q&A evaluation set."""
    target = path or (DATASETS_DIR / "archive_qa_v1.jsonl")
    cases: list[ArchiveQACase] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        raw: dict[str, Any] = json.loads(line)
        cases.append(
            ArchiveQACase(
                id=str(raw["id"]),
                answerable=bool(raw["answerable"]),
                question=str(raw["question"]),
                expected_source_id=(
                    str(raw["expected_source_id"]) if raw.get("expected_source_id") else None
                ),
                expected_keywords=[str(k) for k in raw.get("expected_keywords", [])],
            )
        )
    return cases[:limit] if limit is not None else cases


def score_coverage(output: SummaryOutput, key_facts: list[str]) -> float:
    """Measure fraction of expected key facts present in the generated summary."""
    if not key_facts:
        return 1.0
    combined = " ".join(
        [output.headline, *output.bullets, output.why_it_matters]
    ).lower()
    normalized_combined = " ".join(combined.split())

    hits = 0
    for fact in key_facts:
        fact_low = fact.lower().strip()
        if fact_low in normalized_combined:
            hits += 1
            continue
        # Partial token match (all meaningful tokens of fact present)
        tokens = [t for t in fact_low.split() if len(t) >= 2]
        if tokens and all(tok in normalized_combined for tok in tokens):
            hits += 1
    return hits / len(key_facts)


def score_conciseness(output: SummaryOutput) -> float:
    """Return 1.0 when headline <= 90 chars and bullets <= 3 items."""
    ok_headline = len(output.headline) <= 90
    ok_bullets = len(output.bullets) <= 3
    return 1.0 if (ok_headline and ok_bullets) else 0.0


def score_faithfulness_item(
    case: SummaryEvalCase,
    output: SummaryOutput | None,
    llm_client: LLMClient,
) -> float:
    """Use LLM judge to score faithfulness on 'ok' summaries; 1.0 on proper abstention."""
    if output is None:
        return 0.0
    if case.expected_status == "insufficient_text":
        return 1.0 if output.status == "insufficient_text" else 0.0
    if output.status != "ok":
        return 0.0
    try:
        judge = llm_client.judge_faithfulness(article_text=case.text, summary=output)
        return float(judge.output.score)
    except SummaryGenerationError:
        return 0.0


def evaluate_clustering_pairs(
    pairs: list[ClusteringPair],
    embedder: EmbeddingClient,
    threshold: float = 0.82,
) -> dict[str, float]:
    """Compute precision, recall, and F1 on hand-labeled same/different story pairs."""
    if not pairs:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0, "threshold": threshold}

    texts_a = [build_embedding_text(p.title_a, p.text_a) for p in pairs]
    texts_b = [build_embedding_text(p.title_b, p.text_b) for p in pairs]
    vecs_a = embedder.embed_texts(texts_a)
    vecs_b = embedder.embed_texts(texts_b)

    tp = fp = fn = 0
    for pair, va, vb in zip(pairs, vecs_a, vecs_b, strict=True):
        predicted_same = cosine_similarity(va, vb) >= threshold
        if predicted_same and pair.same_story:
            tp += 1
        elif predicted_same and not pair.same_story:
            fp += 1
        elif not predicted_same and pair.same_story:
            fn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return {
        "threshold": threshold,
        "tp": float(tp),
        "fp": float(fp),
        "fn": float(fn),
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def make_article_input(case: SummaryEvalCase) -> ArticleInput:
    """Convert a SummaryEvalCase into an ArticleInput."""
    return ArticleInput(
        title=case.title,
        source_name=case.source_name,
        published_at=case.published_at,
        text=case.text,
    )
