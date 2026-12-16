"""Unit tests for LangGraph HITL approvals, personalization, and weekly roll-ups."""

from datetime import timedelta

import httpx
import respx
from sqlalchemy.orm import Session, sessionmaker
from tests.conftest import FakeDeliverer

from newsdigest.bot.approval_graph import resume_approval, start_pending_approval
from newsdigest.config import Settings
from newsdigest.db.models import Article, Digest, Feedback, Source, Summary, User, utc_now
from newsdigest.jobs.run_digest import run
from newsdigest.pipeline.cluster import StoryCandidate, StoryGroup
from newsdigest.pipeline.personalize import recompute_user_preferences
from newsdigest.pipeline.rank import rank_stories, score_story_with_reason
from newsdigest.pipeline.weekly import build_weekly_digest


@respx.mock
def test_hitl_pending_source_never_fetches_until_approved(
    db_session_factory: sessionmaker[Session],
) -> None:
    route = respx.get("https://pending.example.com/rss").mock(return_value=httpx.Response(200))

    with db_session_factory() as session:
        user = User(id=1, email="hitl@example.com", password_hash="h")
        session.add(user)
        session.flush()
        src = Source(
            user_id=1,
            name="Pending",
            feed_url="https://pending.example.com/rss",
            status="pending_approval",
        )
        session.add(src)
        session.flush()
        start_pending_approval(session, user_id=1, kind="source", target_id=src.id)
        session.commit()
        src_id = src.id

    with httpx.Client() as client:
        stats = run(
            user_id=1,
            dry_run=True,
            settings=Settings(),
            session_factory=db_session_factory,
            http_client=client,
            sync_yaml=False,
        )
    assert stats.sources_checked == 0
    assert route.call_count == 0

    # Rejecting keeps status='rejected' and never fetches
    with db_session_factory() as session:
        final = resume_approval(session, user_id=1, kind="source", target_id=src_id, approved=False)
        session.commit()
        assert final == "rejected"

    with httpx.Client() as client:
        stats2 = run(
            user_id=1,
            dry_run=True,
            settings=Settings(),
            session_factory=db_session_factory,
            http_client=client,
            sync_yaml=False,
        )
    assert stats2.sources_checked == 0


def test_personalization_shifts_ranking_and_explains_why_this_item(
    db_session_factory: sessionmaker[Session],
) -> None:
    now = utc_now()
    with db_session_factory() as session:
        user = User(id=1, email="p@example.com", password_hash="h")
        session.add(user)
        session.flush()

        s_py = Source(user_id=1, name="Python Blog", feed_url="https://py.example/rss")
        s_ads = Source(user_id=1, name="Hype Wire", feed_url="https://hype.example/rss")
        session.add_all([s_py, s_ads])
        session.flush()

        a_py = Article(
            source_id=s_py.id,
            guid="py1",
            url="https://py.example/1",
            canonical_url="https://py.example/1",
            title="Python 3.14 speedups",
            published_at=now - timedelta(hours=2),
            fetched_at=now,
            content_hash="h_py1",
            extracted_text="Python interpreter speedup.",
            extraction_status="ok",
        )
        a_ads = Article(
            source_id=s_ads.id,
            guid="ads1",
            url="https://hype.example/1",
            canonical_url="https://hype.example/1",
            title="Crypto token rally",
            published_at=now - timedelta(hours=1),
            fetched_at=now,
            content_hash="h_ads1",
            extracted_text="Token price moved.",
            extraction_status="ok",
        )
        session.add_all([a_py, a_ads])
        session.flush()

        sum_py = Summary(
            article_id=a_py.id,
            model="m",
            prompt_version="v2",
            headline="Python 3.14 speedups",
            bullets=["11% faster."],
            topics=["python"],
            importance=3,
            status="ok",
        )
        sum_ads = Summary(
            article_id=a_ads.id,
            model="m",
            prompt_version="v2",
            headline="Crypto token rally",
            bullets=["Token moved."],
            topics=["crypto"],
            importance=3,
            status="ok",
        )
        session.add_all([sum_py, sum_ads])
        session.flush()

        # Before feedback: a_ads is slightly newer -> ranks first
        g_py = StoryGroup(primary=StoryCandidate(a_py, s_py, sum_py), members=[])
        g_ads = StoryGroup(primary=StoryCandidate(a_ads, s_ads, sum_ads), members=[])
        g_py.members = [g_py.primary]
        g_ads.members = [g_ads.primary]
        before = rank_stories([g_py, g_ads], max_items=2, user=user, now=now)
        assert before[0].primary.article.id == a_ads.id

        # User thumbs-up Python and thumbs-down Crypto
        session.add_all(
            [
                Feedback(user_id=1, article_id=a_py.id, rating=1),
                Feedback(user_id=1, article_id=a_ads.id, rating=-1),
            ]
        )
        session.flush()
        recompute_user_preferences(session, user)
        session.commit()

        after = rank_stories([g_py, g_ads], max_items=2, user=user, now=now)
        assert after[0].primary.article.id == a_py.id
        _, reason = score_story_with_reason(after[0], user=user, now=now)
        assert "python" in reason.lower()
        assert "boosted source" in reason.lower()

        # Weekly roll-up builds weekly digest from last 7 days
        weekly = build_weekly_digest(session=session, user=user, lookback_days=7, max_items=5)
        assert weekly.digest.digest_type == "weekly"
        assert weekly.item_count == 2
        assert "Weekly Top Stories" in weekly.payload.subject


@respx.mock
def test_digest_awaiting_approval_mode_blocks_delivery_until_approved(
    db_session_factory: sessionmaker[Session],
) -> None:
    with db_session_factory() as session:
        user = User(
            id=1,
            email="approve@example.com",
            password_hash="h",
            require_digest_approval=True,
        )
        session.add(user)
        session.flush()
        src = Source(user_id=1, name="Blog", feed_url="https://blog.example/rss")
        session.add(src)
        session.flush()
        art = Article(
            source_id=src.id,
            guid="b1",
            url="https://blog.example/1",
            canonical_url="https://blog.example/1",
            title="New Release",
            fetched_at=utc_now(),
            content_hash="hb1",
            extracted_text=None,
            extraction_status="failed",
        )
        session.add(art)
        session.commit()

    deliverer = FakeDeliverer()
    respx.get("https://blog.example/rss").mock(return_value=httpx.Response(304))

    with httpx.Client() as client:
        stats = run(
            user_id=1,
            dry_run=False,
            settings=Settings(),
            session_factory=db_session_factory,
            http_client=client,
            deliverer=deliverer,
            sync_yaml=False,
        )
    assert stats.delivery_status == "awaiting_approval"
    assert len(deliverer.sent) == 0

    with db_session_factory() as session:
        digest = session.query(Digest).first()
        assert digest is not None and digest.status == "awaiting_approval"
