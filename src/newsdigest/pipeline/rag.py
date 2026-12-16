"""Hybrid archive retrieval (pgvector + full-text with Reciprocal Rank Fusion) and Q&A."""

import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from newsdigest.db.models import Article, Source, Summary
from newsdigest.llm.client import LLMClient, SummaryGenerationError
from newsdigest.llm.embeddings import EmbeddingClient
from newsdigest.pipeline.cluster import cosine_similarity

_STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)
_WORD_RE = re.compile(r"[a-z0-9]+")

ABSTAIN_MESSAGE = "I could not find enough evidence in your news archive to answer that question."


@dataclass(slots=True)
class RetrievedArticle:
    """One candidate article retrieved from the user's archive."""

    article_id: int
    title: str
    url: str
    source_name: str
    published_at: datetime | None
    snippet: str
    rrf_score: float
    keyword_hits: int = 0
    vector_score: float = 0.0


@dataclass(slots=True)
class Citation:
    """Source link citation attached to an Archive Q&A answer."""

    article_id: int
    title: str
    url: str
    source_name: str


@dataclass(slots=True)
class AskResult:
    """Final Archive Q&A response with abstention flag and source citations."""

    abstained: bool
    answer: str
    citations: list[Citation] = field(default_factory=list)
    retrieved: list[RetrievedArticle] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0


def _tokenize_query(query: str) -> list[str]:
    tokens = [t for t in _WORD_RE.findall(query.lower()) if len(t) >= 2 and t not in _STOP_WORDS]
    return list(dict.fromkeys(tokens))


def _keyword_score(tokens: list[str], title: str, text_body: str) -> tuple[int, float]:
    if not tokens:
        return 0, 0.0
    title_low = title.lower()
    body_low = text_body.lower()
    hits = 0
    score = 0.0
    for tok in tokens:
        in_title = tok in title_low
        in_body = tok in body_low
        if in_title or in_body:
            hits += 1
            score += 2.0 if in_title else 1.0
    return hits, score


def _build_snippet(article: Article, summary: Summary | None) -> str:
    parts: list[str] = []
    if summary and summary.status == "ok" and summary.bullets:
        parts.append("Summary: " + " ".join(summary.bullets))
    if article.extracted_text:
        parts.append(article.extracted_text[:1500])
    return "\n".join(parts).strip() or article.title


def hybrid_retrieve(
    session: Session,
    user_id: int,
    query: str,
    embedder: EmbeddingClient | None = None,
    top_k: int = 6,
    rrf_k: int = 60,
) -> list[RetrievedArticle]:
    """Retrieve relevant archive articles via vector + full-text search fused with RRF."""
    tokens = _tokenize_query(query)
    if not tokens and embedder is None:
        return []

    rows = session.execute(
        select(Article, Source)
        .join(Source, Article.source_id == Source.id)
        .where(Source.user_id == user_id)
        .order_by(Article.id.desc())
        .limit(500)
    ).all()
    if not rows:
        return []

    articles_by_id: dict[int, tuple[Article, Source]] = {r[0].id: (r[0], r[1]) for r in rows}
    article_ids = list(articles_by_id.keys())
    summaries_by_article: dict[int, Summary] = {}
    for s in session.scalars(
        select(Summary).where(Summary.article_id.in_(article_ids)).order_by(Summary.id.asc())
    ).all():
        summaries_by_article[s.article_id] = s

    # 1. Full-text / keyword ranking
    fts_ranked: list[tuple[int, int, float]] = []
    dialect_name = session.bind.dialect.name if session.bind is not None else "sqlite"
    if dialect_name == "postgresql":
        fts_sql = text(
            """
            SELECT a.id,
                   ts_rank_cd(
                       to_tsvector(
                           'english',
                           coalesce(a.title, '') || ' ' || coalesce(a.extracted_text, '')
                       ),
                       plainto_tsquery('english', :q)
                   ) AS rank_score
            FROM articles a
            JOIN sources s ON a.source_id = s.id
            WHERE s.user_id = :uid
              AND to_tsvector(
                  'english',
                  coalesce(a.title, '') || ' ' || coalesce(a.extracted_text, '')
              ) @@ plainto_tsquery('english', :q)
            ORDER BY rank_score DESC
            LIMIT :lim
            """
        )
        pg_rows = session.execute(fts_sql, {"q": query, "uid": user_id, "lim": top_k * 3}).all()
        for r in pg_rows:
            art_id = int(r[0])
            art, _ = articles_by_id[art_id]
            hits, _ = _keyword_score(tokens, art.title, art.extracted_text or "")
            fts_ranked.append((art_id, max(1, hits), float(r[1])))
    else:
        for art_id, (art, _) in articles_by_id.items():
            summary = summaries_by_article.get(art_id)
            searchable = _build_snippet(art, summary)
            hits, k_score = _keyword_score(tokens, art.title, searchable)
            if hits > 0:
                fts_ranked.append((art_id, hits, k_score))
        fts_ranked.sort(key=lambda item: item[2], reverse=True)
        fts_ranked = fts_ranked[: top_k * 3]

    # 2. Vector similarity ranking
    vec_ranked: list[tuple[int, float]] = []
    if embedder is not None:
        query_vecs = embedder.embed_texts([query])
        if query_vecs:
            q_vec = query_vecs[0]
            if dialect_name == "postgresql":
                vec_sql = text(
                    """
                    SELECT a.id, 1.0 - (a.embedding <=> CAST(:qvec AS vector)) AS sim
                    FROM articles a
                    JOIN sources s ON a.source_id = s.id
                    WHERE s.user_id = :uid AND a.embedding IS NOT NULL
                    ORDER BY a.embedding <=> CAST(:qvec AS vector)
                    LIMIT :lim
                    """
                )
                vec_str = "[" + ",".join(str(x) for x in q_vec) + "]"
                pg_vec_rows = session.execute(
                    vec_sql, {"qvec": vec_str, "uid": user_id, "lim": top_k * 3}
                ).all()
                for r in pg_vec_rows:
                    vec_ranked.append((int(r[0]), float(r[1])))
            else:
                for art_id, (art, _) in articles_by_id.items():
                    if art.embedding:
                        sim = cosine_similarity(q_vec, art.embedding)
                        vec_ranked.append((art_id, sim))
                vec_ranked.sort(key=lambda item: item[1], reverse=True)
                vec_ranked = vec_ranked[: top_k * 3]

    # 3. Reciprocal Rank Fusion
    rrf_scores: dict[int, float] = {}
    kw_hits_map: dict[int, int] = {}
    vec_score_map: dict[int, float] = {}

    for rank, (art_id, hits, _) in enumerate(fts_ranked, start=1):
        rrf_scores[art_id] = rrf_scores.get(art_id, 0.0) + (1.0 / (rrf_k + rank))
        kw_hits_map[art_id] = hits

    for rank, (art_id, sim) in enumerate(vec_ranked, start=1):
        vec_score_map[art_id] = sim
        if sim >= 0.30 or art_id in kw_hits_map:
            rrf_scores[art_id] = rrf_scores.get(art_id, 0.0) + (1.0 / (rrf_k + rank))

    # Require at least one keyword hit or strong vector match so irrelevant queries abstain cleanly
    candidates: list[RetrievedArticle] = []
    for art_id, rrf in rrf_scores.items():
        hits = kw_hits_map.get(art_id, 0)
        sim = vec_score_map.get(art_id, 0.0)
        if hits == 0 and sim < 0.45:
            continue
        art, src = articles_by_id[art_id]
        candidates.append(
            RetrievedArticle(
                article_id=art_id,
                title=art.title,
                url=art.url,
                source_name=src.name,
                published_at=art.published_at,
                snippet=_build_snippet(art, summaries_by_article.get(art_id)),
                rrf_score=rrf,
                keyword_hits=hits,
                vector_score=sim,
            )
        )

    candidates.sort(key=lambda c: (c.rrf_score, c.keyword_hits, c.vector_score), reverse=True)
    return candidates[:top_k]


def ask_archive(
    session: Session,
    user_id: int,
    question: str,
    llm_client: LLMClient,
    embedder: EmbeddingClient | None = None,
    top_k: int = 6,
) -> AskResult:
    """Answer a user question from their news archive with citations or abstain."""
    retrieved = hybrid_retrieve(
        session=session,
        user_id=user_id,
        query=question,
        embedder=embedder,
        top_k=top_k,
    )
    if not retrieved:
        return AskResult(abstained=True, answer=ABSTAIN_MESSAGE, citations=[], retrieved=[])

    context_payload: list[dict[str, str | int]] = [
        {
            "article_id": item.article_id,
            "source_name": item.source_name,
            "title": item.title,
            "snippet": item.snippet,
        }
        for item in retrieved
    ]

    try:
        res = llm_client.answer_from_archive(question=question, context_items=context_payload)
    except SummaryGenerationError:
        return AskResult(
            abstained=True,
            answer=ABSTAIN_MESSAGE,
            citations=[],
            retrieved=retrieved,
        )

    by_id = {item.article_id: item for item in retrieved}
    citations: list[Citation] = []
    seen_cites: set[int] = set()
    for cid in res.output.cited_ids:
        if cid in by_id and cid not in seen_cites:
            art_item = by_id[cid]
            citations.append(
                Citation(
                    article_id=art_item.article_id,
                    title=art_item.title,
                    url=art_item.url,
                    source_name=art_item.source_name,
                )
            )
            seen_cites.add(cid)

    if res.output.abstained or not citations:
        return AskResult(
            abstained=True,
            answer=res.output.answer if res.output.abstained else ABSTAIN_MESSAGE,
            citations=[],
            retrieved=retrieved,
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            cost_estimate=res.cost_estimate,
        )

    return AskResult(
        abstained=False,
        answer=res.output.answer,
        citations=citations,
        retrieved=retrieved,
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
        cost_estimate=res.cost_estimate,
    )
