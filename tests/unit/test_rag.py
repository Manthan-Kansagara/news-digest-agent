"""Unit tests for hybrid Archive RAG retrieval, citations, abstention, and 30-Q eval."""

import json

from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import FakeLLMProvider

from newsdigest.db.models import Article, Source, Summary, User, utc_now
from newsdigest.evals.run_eval import OfflineBoWEmbedder, evaluate_rag_qa
from newsdigest.llm.client import LLMClient
from newsdigest.pipeline.rag import ask_archive, hybrid_retrieve


def test_hybrid_retrieve_and_ask_archive_citations_vs_abstention(
    db_session_factory: sessionmaker[Session],
) -> None:
    embedder = OfflineBoWEmbedder()
    now = utc_now()

    with db_session_factory() as session:
        user = User(id=1, email="rag@example.com", password_hash="h")
        session.add(user)
        session.flush()
        src = Source(user_id=1, name="Mint", feed_url="https://mint.example/rss")
        session.add(src)
        session.flush()

        art = Article(
            source_id=src.id,
            guid="rbi-1",
            url="https://mint.example/rbi-repo",
            canonical_url="https://mint.example/rbi-repo",
            title="RBI Holds Repo Rate at 6.25%",
            published_at=now,
            fetched_at=now,
            content_hash="h_rbi",
            extracted_text=(
                "The Reserve Bank of India kept its benchmark repo rate at 6.25 percent."
            ),
            extraction_status="ok",
            embedding=embedder.embed_texts(
                ["RBI Holds Repo Rate at 6.25% Reserve Bank of India repo rate 6.25 percent"]
            )[0],
        )
        session.add(art)
        session.flush()
        session.add(
            Summary(
                article_id=art.id,
                model="m",
                prompt_version="v2",
                headline="RBI holds repo rate at 6.25%",
                bullets=["RBI kept the benchmark repo rate at 6.25%."],
                status="ok",
                importance=4,
            )
        )
        session.commit()
        art_id = art.id

    answer_json = json.dumps(
        {
            "abstained": False,
            "answer": "The RBI kept its benchmark repo rate unchanged at 6.25 percent.",
            "cited_ids": [art_id],
        }
    )
    provider = FakeLLMProvider(responses=[answer_json])
    llm_client = LLMClient(provider=provider, sleep_fn=lambda _: None)

    with db_session_factory() as session:
        hits = hybrid_retrieve(
            session=session,
            user_id=1,
            query="What repo rate did RBI hold?",
            embedder=embedder,
        )
        assert len(hits) == 1
        assert hits[0].article_id == art_id

        ans = ask_archive(
            session=session,
            user_id=1,
            question="What repo rate did RBI hold?",
            llm_client=llm_client,
            embedder=embedder,
        )
        assert not ans.abstained
        assert "6.25" in ans.answer
        assert len(ans.citations) == 1
        assert ans.citations[0].url == "https://mint.example/rbi-repo"

        # Unrelated query abstains before even calling LLM
        abstain = ask_archive(
            session=session,
            user_id=1,
            question="Who won the Wimbledon tennis final in 2026?",
            llm_client=llm_client,
            embedder=embedder,
        )
        assert abstain.abstained
        assert abstain.citations == []
        assert len(provider.calls) == 1


def test_offline_archive_qa_eval_passes_targets() -> None:
    metrics = evaluate_rag_qa(offline=True)
    assert metrics["questions"] == 30.0
    assert metrics["source_hit_rate"] == 1.0
    assert metrics["abstention_accuracy"] >= 0.9
