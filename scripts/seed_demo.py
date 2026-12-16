"""Idempotent demo seed script for testing all features without LLM spend.

Usage:
    uv run python scripts/seed_demo.py
    uv run python scripts/seed_demo.py --reset
"""

import argparse
import hashlib
import math
import secrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.api.auth.security import hash_password
from newsdigest.bot.approval_graph import start_pending_approval
from newsdigest.config import get_settings
from newsdigest.db.cleanup import delete_user_tree
from newsdigest.db.models import (
    Article,
    Cluster,
    ClusterArticle,
    Digest,
    DigestItem,
    Feedback,
    JobRun,
    Source,
    Summary,
    User,
    utc_now,
)
from newsdigest.db.session import build_engine, create_session_factory, init_db, session_scope


def _bow_1536(text: str) -> list[float]:
    """Build a deterministic 1536-dim normalized vector matching pgvector Vector(1536)."""
    dims = 1536
    vec = [0.0] * dims
    tokens = [t.strip(".,:;!?()[]{}\"'").lower() for t in text.split() if len(t) >= 2]
    for tok in tokens:
        idx = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=4).digest(), "little")
        vec[idx % dims] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    return [v / norm for v in vec] if norm > 0 else vec


def seed_demo(reset: bool = False, database_url: str | None = None) -> dict[str, int]:
    """Seed isolated demo users, sources, clusters, digests, HITL approvals, and feedback."""
    settings = get_settings()
    db_url = database_url or settings.database_url
    engine = build_engine(db_url)
    if db_url.startswith("sqlite"):
        init_db(engine)
    sf = create_session_factory(engine)
    try:
        return _seed_with_session(sf, reset=reset)
    finally:
        engine.dispose()


def _seed_with_session(sf: sessionmaker[Session], reset: bool) -> dict[str, int]:
    now = utc_now()
    with session_scope(sf) as session:
        if reset:
            for demo_email in (
                "alice@example.com",
                "bob@example.com",
                "alice@demo.local",
                "bob@demo.local",
            ):
                existing_user = session.scalar(select(User).where(User.email == demo_email))
                if existing_user is not None:
                    delete_user_tree(session, existing_user.id)

        alice = session.scalar(select(User).where(User.email == "alice@example.com"))
        if alice is None:
            alice = User(
                email="alice@example.com",
                password_hash=hash_password("Password123!"),
                timezone="Asia/Kolkata",
                digest_time="06:00",
                summary_style="concise",
                max_items=15,
                email_enabled=True,
                telegram_enabled=False,
                require_digest_approval=False,
                auto_schedule_enabled=False,
                topic_weights={"fintech": 0.25, "databases": 0.25},
                telegram_link_token=secrets.token_urlsafe(12),
            )
            session.add(alice)
            session.flush()

            src_mint = Source(
                user_id=alice.id,
                name="Mint Markets",
                site_url="https://www.livemint.com",
                feed_url="https://www.livemint.com/rss/markets",
                status="active",
                weight=1.25,
                last_checked_at=now - timedelta(minutes=15),
            )
            src_et = Source(
                user_id=alice.id,
                name="Economic Times: Markets",
                site_url="https://economictimes.indiatimes.com",
                feed_url="https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
                status="active",
                weight=1.0,
                last_checked_at=now - timedelta(minutes=15),
            )
            src_hn = Source(
                user_id=alice.id,
                name="Hacker News",
                site_url="https://news.ycombinator.com",
                feed_url="https://news.ycombinator.com/rss",
                status="active",
                weight=1.0,
                last_checked_at=now - timedelta(minutes=15),
            )
            src_pending = Source(
                user_id=alice.id,
                name="GitHub Blog (Pending HITL)",
                site_url="https://github.blog",
                feed_url="https://github.blog/feed/",
                status="pending_approval",
                weight=1.0,
            )
            session.add_all([src_mint, src_et, src_hn, src_pending])
            session.flush()
            start_pending_approval(
                session, user_id=alice.id, kind="source", target_id=src_pending.id
            )

            a_rbi_mint = Article(
                source_id=src_mint.id,
                guid="demo-rbi-mint",
                url="https://www.livemint.com/demo/rbi-repo-625",
                canonical_url="https://www.livemint.com/demo/rbi-repo-625",
                title="RBI Holds Policy Repo Rate Steady at 6.25%",
                published_at=now - timedelta(hours=3),
                fetched_at=now - timedelta(minutes=20),
                content_hash="demo_hash_rbi_1",
                extracted_text=(
                    "The Reserve Bank of India kept its benchmark repo rate unchanged at 6.25 "
                    "percent in a 5-1 Monetary Policy Committee vote on Thursday. Governor Sanjay "
                    "Malhotra cited easing food inflation and a 6.8 percent GDP growth forecast."
                ),
                extraction_status="ok",
                embedding=_bow_1536("RBI Holds Policy Repo Rate Steady 6.25 percent MPC"),
            )
            a_rbi_et = Article(
                source_id=src_et.id,
                guid="demo-rbi-et",
                url="https://economictimes.indiatimes.com/demo/rbi-rate",
                canonical_url="https://economictimes.indiatimes.com/demo/rbi-rate",
                title="Reserve Bank Leaves Key Lending Rate at 6.25 Percent",
                published_at=now - timedelta(hours=2),
                fetched_at=now - timedelta(minutes=20),
                content_hash="demo_hash_rbi_2",
                extracted_text=(
                    "India's central bank maintained the repo rate at 6.25 percent as five of six "
                    "MPC members voted to hold rates steady amid 6.8 percent GDP growth outlook."
                ),
                extraction_status="ok",
                embedding=_bow_1536("Reserve Bank Leaves Lending Rate 6.25 percent MPC"),
            )
            a_upi = Article(
                source_id=src_mint.id,
                guid="demo-upi-nov",
                url="https://www.livemint.com/demo/upi-17b",
                canonical_url="https://www.livemint.com/demo/upi-17b",
                title="UPI Crosses 17.2 Billion Monthly Transactions in November",
                published_at=now - timedelta(hours=5),
                fetched_at=now - timedelta(minutes=20),
                content_hash="demo_hash_upi",
                extracted_text=(
                    "India's Unified Payments Interface processed 17.2 billion transactions worth "
                    "Rs 23.4 lakh crore in November, a 38 percent year-on-year jump per NPCI data."
                ),
                extraction_status="ok",
                embedding=_bow_1536("UPI 17.2 billion monthly transactions November NPCI"),
            )
            a_sqlite = Article(
                source_id=src_hn.id,
                guid="demo-sqlite-347",
                url="https://news.ycombinator.com/demo/sqlite-347",
                canonical_url="https://news.ycombinator.com/demo/sqlite-347",
                title="SQLite 3.47 Adds Faster Query Planner Hints",
                published_at=now - timedelta(hours=4),
                fetched_at=now - timedelta(minutes=20),
                content_hash="demo_hash_sqlite",
                extracted_text=(
                    "SQLite 3.47 reduces latency on multi-join analytical queries by up to 28 "
                    "percent and cuts peak index creation memory by 15 percent."
                ),
                extraction_status="ok",
                embedding=_bow_1536("SQLite 3.47 faster query planner multi-join 28 percent"),
            )
            a_rejected = Article(
                source_id=src_hn.id,
                guid="demo-rejected-1",
                url="https://news.ycombinator.com/demo/extractive-fallback",
                canonical_url="https://news.ycombinator.com/demo/extractive-fallback",
                title="PostgreSQL 18 Enables Async I/O by Default on Linux",
                published_at=now - timedelta(hours=6),
                fetched_at=now - timedelta(minutes=20),
                content_hash="demo_hash_pg18",
                extracted_text=(
                    "PostgreSQL 18 turns on asynchronous I/O for sequential scans on Linux. "
                    "Early cloud NVMe benchmarks measured 2x faster cold-cache reads."
                ),
                extraction_status="ok",
                embedding=_bow_1536("PostgreSQL 18 async IO Linux NVMe 2x faster"),
            )
            a_awaiting = Article(
                source_id=src_et.id,
                guid="demo-sebi-lot",
                url="https://economictimes.indiatimes.com/demo/sebi-lot",
                canonical_url="https://economictimes.indiatimes.com/demo/sebi-lot",
                title="SEBI Raises Minimum Index Derivatives Lot Value to Rs 15 Lakh",
                published_at=now - timedelta(minutes=45),
                fetched_at=now - timedelta(minutes=10),
                content_hash="demo_hash_sebi",
                extracted_text=(
                    "SEBI raised minimum contract values for index derivatives from Rs 5 lakh to "
                    "Rs 15 lakh effective January 2027 after 91% of retail traders lost money."
                ),
                extraction_status="ok",
                embedding=_bow_1536("SEBI raises minimum index derivatives lot Rs 15 lakh"),
            )
            session.add_all([a_rbi_mint, a_rbi_et, a_upi, a_sqlite, a_rejected, a_awaiting])
            session.flush()

            s_rbi = Summary(
                article_id=a_rbi_mint.id,
                model="gpt-6-luna",
                prompt_version="summary_v2",
                headline="RBI holds benchmark repo rate at 6.25% in 5-1 vote",
                bullets=[
                    "MPC voted 5-1 to keep the repo rate unchanged at 6.25%.",
                    "Governor Sanjay Malhotra cited easing food inflation and 6.8% GDP outlook.",
                ],
                why_it_matters=(
                    "Borrowing costs remain steady while growth projections hold at 6.8%."
                ),
                topics=["fintech", "macro"],
                importance=5,
                faithfulness_score=1.0,
                status="ok",
                input_tokens=190,
                output_tokens=62,
                cost_estimate=0.00005,
            )
            s_upi = Summary(
                article_id=a_upi.id,
                model="gpt-6-luna",
                prompt_version="summary_v2",
                headline="UPI processes record 17.2B transactions in November",
                bullets=[
                    "UPI handled 17.2 billion payments worth Rs 23.4 lakh crore in November.",
                    "Volume climbed 38% year-on-year according to NPCI data.",
                ],
                why_it_matters=(
                    "Digital retail payments in India continue rapid double-digit growth."
                ),
                topics=["fintech", "india"],
                importance=4,
                faithfulness_score=1.0,
                status="ok",
                input_tokens=175,
                output_tokens=58,
                cost_estimate=0.00004,
            )
            s_sqlite = Summary(
                article_id=a_sqlite.id,
                model="gpt-6-luna",
                prompt_version="summary_v2",
                headline="SQLite 3.47 cuts multi-join query latency by 28%",
                bullets=[
                    "Query planner upgrades speed up multi-join analytical queries up to 28%.",
                    "Peak memory during index creation drops by 15%.",
                ],
                why_it_matters="Embedded analytics workloads run faster with zero schema changes.",
                topics=["databases", "python"],
                importance=4,
                faithfulness_score=1.0,
                status="ok",
                input_tokens=165,
                output_tokens=55,
                cost_estimate=0.00004,
            )
            s_rejected = Summary(
                article_id=a_rejected.id,
                model="gpt-6-luna",
                prompt_version="summary_v2",
                headline="PostgreSQL 18 Enables Async I/O by Default on Linux",
                bullets=[
                    "PostgreSQL 18 turns on asynchronous I/O for sequential scans on Linux."
                ],
                why_it_matters="",
                topics=["databases"],
                importance=1,
                faithfulness_score=0.4,
                status="rejected",
                input_tokens=200,
                output_tokens=50,
                cost_estimate=0.00005,
            )
            s_awaiting = Summary(
                article_id=a_awaiting.id,
                model="gpt-6-luna",
                prompt_version="summary_v2",
                headline="SEBI lifts minimum F&O contract size to Rs 15 lakh",
                bullets=[
                    "Minimum index derivative contract size rises from Rs 5 lakh to Rs 15 lakh.",
                    "SEBI noted 91% of individual F&O traders lost money over three fiscal years.",
                ],
                why_it_matters="Higher lot thresholds take effect in January 2027.",
                topics=["fintech", "markets"],
                importance=5,
                faithfulness_score=1.0,
                status="ok",
                input_tokens=180,
                output_tokens=60,
                cost_estimate=0.00005,
            )
            session.add_all([s_rbi, s_upi, s_sqlite, s_rejected, s_awaiting])
            session.flush()

            cluster_rbi = Cluster(user_id=alice.id, label=s_rbi.headline)
            session.add(cluster_rbi)
            session.flush()
            session.add_all(
                [
                    ClusterArticle(
                        cluster_id=cluster_rbi.id, article_id=a_rbi_mint.id, is_primary=True
                    ),
                    ClusterArticle(
                        cluster_id=cluster_rbi.id, article_id=a_rbi_et.id, is_primary=False
                    ),
                ]
            )

            d_sent = Digest(
                user_id=alice.id,
                period_start=now - timedelta(hours=12),
                period_end=now - timedelta(hours=1),
                digest_type="daily",
                status="sent",
            )
            d_wait = Digest(
                user_id=alice.id,
                period_start=now - timedelta(hours=1),
                period_end=now,
                digest_type="daily",
                status="awaiting_approval",
            )
            session.add_all([d_sent, d_wait])
            session.flush()

            session.add_all(
                [
                    DigestItem(
                        digest_id=d_sent.id,
                        article_id=a_rbi_mint.id,
                        cluster_id=cluster_rbi.id,
                        position=1,
                        why_this_item=(
                            "Liked topics: fintech (+0.25); boosted source (weight 1.25); "
                            "covered by 2 sources; high importance (5/5)"
                        ),
                    ),
                    DigestItem(
                        digest_id=d_sent.id,
                        article_id=a_rbi_et.id,
                        cluster_id=cluster_rbi.id,
                        position=1,
                        why_this_item="Clustered peer",
                    ),
                    DigestItem(
                        digest_id=d_sent.id,
                        article_id=a_upi.id,
                        position=2,
                        why_this_item="Liked topics: fintech (+0.25); boosted source (weight 1.25)",
                    ),
                    DigestItem(
                        digest_id=d_sent.id,
                        article_id=a_sqlite.id,
                        position=3,
                        why_this_item="Liked topics: databases (+0.25); high importance (4/5)",
                    ),
                    DigestItem(
                        digest_id=d_sent.id,
                        article_id=a_rejected.id,
                        position=4,
                        why_this_item="Extractive fallback after verification threshold",
                    ),
                    DigestItem(
                        digest_id=d_wait.id,
                        article_id=a_awaiting.id,
                        position=1,
                        why_this_item="Liked topics: fintech (+0.25); high importance (5/5)",
                    ),
                ]
            )
            start_pending_approval(session, user_id=alice.id, kind="digest", target_id=d_wait.id)

            session.add_all(
                [
                    Feedback(user_id=alice.id, article_id=a_upi.id, rating=1),
                    Feedback(user_id=alice.id, article_id=a_sqlite.id, rating=1),
                    JobRun(
                        user_id=alice.id,
                        started_at=now - timedelta(hours=2),
                        finished_at=now - timedelta(hours=2) + timedelta(seconds=6),
                        status="ok",
                        stats={
                            "sources_checked": 3,
                            "new_articles": 4,
                            "summarized_ok": 3,
                            "rejected_summaries": 1,
                            "clusters_formed": 1,
                            "delivery_status": "sent",
                            "cost_estimate": 0.00018,
                        },
                    ),
                ]
            )

        bob = session.scalar(select(User).where(User.email == "bob@example.com"))
        if bob is None:
            bob = User(
                email="bob@example.com",
                password_hash=hash_password("Password123!"),
                timezone="Asia/Kolkata",
                digest_time="07:00",
                summary_style="concise",
                max_items=10,
                auto_schedule_enabled=False,
                telegram_link_token=secrets.token_urlsafe(12),
            )
            session.add(bob)
            session.flush()

            src_cf = Source(
                user_id=bob.id,
                name="Cloudflare Blog",
                site_url="https://blog.cloudflare.com",
                feed_url="https://blog.cloudflare.com/rss/",
                status="active",
            )
            session.add(src_cf)
            session.flush()

            a_cf = Article(
                source_id=src_cf.id,
                guid="demo-cf-workers",
                url="https://blog.cloudflare.com/demo/workers-3ms",
                canonical_url="https://blog.cloudflare.com/demo/workers-3ms",
                title="Cloudflare Cuts Workers Cold Start Overhead to 3ms",
                published_at=now - timedelta(hours=2),
                fetched_at=now - timedelta(minutes=10),
                content_hash="demo_hash_cf",
                extracted_text=(
                    "Cloudflare announced isolate pre-warming across 330 edge cities cutting "
                    "JavaScript Workers cold-start overhead to under 3 milliseconds."
                ),
                extraction_status="ok",
                embedding=_bow_1536("Cloudflare Workers cold start 3 milliseconds edge"),
            )
            session.add(a_cf)
            session.flush()
            session.add(
                Summary(
                    article_id=a_cf.id,
                    model="gpt-6-luna",
                    prompt_version="summary_v2",
                    headline="Cloudflare cuts Workers cold starts under 3ms",
                    bullets=["Pre-warmed V8 isolates cut cold starts below 3ms across 330 cities."],
                    why_it_matters="Serverless edge APIs respond without cold-start spikes.",
                    topics=["edge", "cloudflare"],
                    importance=4,
                    faithfulness_score=1.0,
                    status="ok",
                )
            )
            d_bob = Digest(
                user_id=bob.id,
                period_start=now - timedelta(hours=4),
                period_end=now,
                digest_type="daily",
                status="sent",
            )
            session.add(d_bob)
            session.flush()
            session.add(
                DigestItem(
                    digest_id=d_bob.id,
                    article_id=a_cf.id,
                    position=1,
                    why_this_item="high importance (4/5) · recent story",
                )
            )

        session.flush()
        return {"alice_id": alice.id, "bob_id": bob.id}


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo users and sample digest data.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Delete and re-create demo users (alice@demo.local, bob@demo.local).",
    )
    args = parser.parse_args()

    ids = seed_demo(reset=args.reset)
    print("Demo data ready:")
    print(
        f"  User A (alice): email=alice@example.com | password=Password123! | id={ids['alice_id']}"
    )
    print(
        f"  User B (bob):   email=bob@example.com   | password=Password123! | id={ids['bob_id']}"
    )
    print("\nTry these right away in the UI:")
    print(
        "  1. Login as alice@example.com -> Digests shows clustered RBI item, "
        "Extractive fallback, & awaiting_approval banner"
    )
    print("  2. Sources shows 'GitHub Blog (Pending HITL)' with Approve / Reject buttons")
    print(
        "  3. Ask Archive: 'What repo rate did RBI hold?' (cited) vs "
        "'Who won the 2026 FIFA World Cup?' (abstained)"
    )
    print("  4. Login as bob@example.com -> sees only Cloudflare Blog (isolated from Alice)")


if __name__ == "__main__":
    main()
