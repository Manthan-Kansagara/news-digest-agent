"""Run prompt, model, LangGraph-verify, and clustering evaluations and record EvalRun rows.

Usage:
    # Free deterministic offline verification (FakeLLM + local BoW embeddings):
    uv run python -m newsdigest.evals.run_eval --offline

    # Live comparison (careful with OpenAI credits; start with --limit 10 --split held_out):
    uv run python -m newsdigest.evals.run_eval --models gpt-6-luna,gpt-5.4-nano --limit 10
"""

import argparse
import hashlib
import json
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from newsdigest.config import get_settings
from newsdigest.db.models import Article, EvalRun, Source, User, utc_now
from newsdigest.db.session import build_engine, create_session_factory, init_db, session_scope
from newsdigest.evals.judges import (
    ClusteringPair,
    SummaryEvalCase,
    evaluate_clustering_pairs,
    load_archive_qa_dataset,
    load_clustering_pairs,
    load_summary_dataset,
    make_article_input,
    score_conciseness,
    score_coverage,
    score_faithfulness_item,
)
from newsdigest.llm.client import LLMClient, RawCompletion, SummaryGenerationError
from newsdigest.llm.embeddings import EmbeddingClient, OpenAIEmbeddingClient, build_embedding_text
from newsdigest.llm.providers.openai_provider import OpenAIProvider
from newsdigest.pipeline.cluster import cosine_similarity
from newsdigest.pipeline.graph import build_summary_graph, run_summary_graph
from newsdigest.pipeline.rag import ask_archive


class OfflineEvalLLMProvider:
    """Deterministic mock provider for $0 offline eval testing."""

    def __init__(self, model_name: str = "offline-fake") -> None:
        self.model_name = model_name

    def complete_json(self, system_prompt: str, user_prompt: str) -> RawCompletion:
        if "<question>" in user_prompt and "<context>" in user_prompt:
            q_text = user_prompt.split("<question>", 1)[1].split("</question>", 1)[0].strip()
            ctx_text = user_prompt.split("<context>", 1)[1].split("</context>", 1)[0].strip()
            # Find first snippet matching query keywords
            q_words = [w.strip("?.,!").lower() for w in q_text.split() if len(w.strip("?.,!")) >= 4]
            blocks = [b.strip() for b in ctx_text.split("---") if b.strip()]
            best_block = ""
            best_hits = 0
            best_id = None
            for blk in blocks:
                low = blk.lower()
                hits = sum(1 for w in q_words if w in low)
                if hits > best_hits:
                    best_hits = hits
                    best_block = blk
                    if blk.startswith("[id="):
                        id_part = blk.split("]", 1)[0].removeprefix("[id=")
                        best_id = int(id_part)
            if best_hits < 2 or best_id is None:
                return RawCompletion(
                    raw_text=json.dumps(
                        {
                            "abstained": True,
                            "answer": "I could not find enough evidence in your news archive.",
                            "cited_ids": [],
                        }
                    ),
                    input_tokens=80,
                    output_tokens=20,
                )
            lines = best_block.splitlines()
            body = lines[1] if len(lines) > 1 else best_block
            return RawCompletion(
                raw_text=json.dumps(
                    {"abstained": False, "answer": body[:240], "cited_ids": [best_id]}
                ),
                input_tokens=120,
                output_tokens=40,
            )

        if "<summary>" in user_prompt:
            # Judge prompt: check whether key words from summary appear in <article>
            art_part, _, sum_part = user_prompt.partition("<summary>")
            art_low = art_part.lower()
            hallucinated = "unverified claim" in sum_part.lower() and "unverified" not in art_low
            score = 0.25 if hallucinated else 1.0
            verdict = "fail" if hallucinated else "pass"
            payload = {
                "claims": [
                    {"claim": "checked", "supported": not hallucinated, "reason": "offline"}
                ],
                "score": score,
                "verdict": verdict,
            }
            return RawCompletion(raw_text=json.dumps(payload), input_tokens=80, output_tokens=30)

        # Summarizer prompt: simulate realistic insufficient_text + v1 vs v2 improvement
        is_v1 = "Quote numbers" not in system_prompt and "Verbatim" not in system_prompt.title()
        lines = [line for line in user_prompt.splitlines() if line.startswith(("Title:", "Text:"))]
        title = lines[0].removeprefix("Title:").strip() if lines else "Article"
        body = lines[1].removeprefix("Text:").strip() if len(lines) > 1 else ""
        if (
            len(body) < 100
            or "subscribe to" in body.lower()
            or "enable javascript" in body.lower()
        ):
            payload = {
                "status": "insufficient_text",
                "headline": title[:90],
                "bullets": [],
                "why_it_matters": "",
                "topics": [],
                "importance": 1,
            }
            return RawCompletion(raw_text=json.dumps(payload), input_tokens=90, output_tokens=20)

        first_sent = body.split(".")[0].strip()
        if is_v1 and len(body) % 7 == 0:
            # Simulate occasional v1 hallucination caught by v2/LangGraph judge
            bullets = [f"{first_sent}.", "Unverified claim added outside text."]
        else:
            bullets = [f"{first_sent}."[:160], body[:180]]

        payload = {
            "status": "ok",
            "headline": title[:90],
            "bullets": bullets,
            "why_it_matters": first_sent[:140],
            "topics": ["tech"],
            "importance": 3,
        }
        return RawCompletion(raw_text=json.dumps(payload), input_tokens=150, output_tokens=55)


class OfflineBoWEmbedder:
    """Deterministic hashed bag-of-words + bigram embedder for offline clustering evals."""

    model_name = "offline-bow-256"

    def __init__(self, dims: int = 256) -> None:
        self.dims = dims

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dims
            tokens = [t.strip(".,:;!?()[]{}\"'").lower() for t in text.split()]
            tokens = [t for t in tokens if len(t) >= 2]
            features = list(tokens) + [
                f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)
            ]
            for feat in features:
                digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=4).digest()
                idx = int.from_bytes(digest, "little") % self.dims
                vec[idx] += 1.0
            norm = math.sqrt(sum(v * v for v in vec))
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


@dataclass(slots=True)
class EvalExperimentResult:
    """Aggregated evaluation metrics for one prompt/model/graph configuration."""

    name: str
    prompt_version: str
    model: str
    use_verify_graph: bool
    items: int
    faithfulness: float
    coverage: float
    conciseness: float
    schema_valid_rate: float
    abstention_accuracy: float
    avg_latency_s: float
    total_cost_usd: float


def run_summary_experiment(
    cases: list[SummaryEvalCase],
    llm_client: LLMClient,
    prompt_version: str,
    use_verify_graph: bool,
    verbose: bool = False,
    max_workers: int = 1,
) -> EvalExperimentResult:
    """Evaluate one (model, prompt_version, verify_graph) configuration across cases."""
    mode_tag = "graph+verify" if use_verify_graph else "direct"
    if verbose:
        print(
            f"Running {llm_client.provider.model_name} | {prompt_version} | {mode_tag} "
            f"({len(cases)} items)...",
            end="",
            flush=True,
        )

    t_start = time.perf_counter()

    def _eval_one(
        case: SummaryEvalCase,
    ) -> tuple[float, float, float, bool, int, int, float, float]:
        item_t0 = time.perf_counter()
        article_in = make_article_input(case)
        output = None
        precomputed_faithfulness: float | None = None
        cost = 0.0
        schema_valid = False
        abs_total = 0
        abs_ok = 0

        if use_verify_graph:
            graph = build_summary_graph(llm_client=llm_client, verify=True)
            state = run_summary_graph(
                graph=graph,
                article=article_in,
                prompt_version=prompt_version,
                retry_prompt_version="summary_v2",
                max_retries=1,
            )
            cost += state["cost_estimate"]
            if state["summary_result"] is not None:
                schema_valid = True
                if state["status"] in {"ok", "insufficient_text"}:
                    output = state["summary_result"].output
            if state["judge_result"] is not None:
                precomputed_faithfulness = float(state["judge_result"].output.score)
            if state["status"] == "rejected":
                return (1.0, 0.0, 1.0, schema_valid, 0, 0, cost, time.perf_counter() - item_t0)
        else:
            try:
                res = llm_client.summarize(article_in, prompt_version_override=prompt_version)
                schema_valid = True
                output = res.output
                cost += res.cost_estimate
            except SummaryGenerationError:
                output = None

        if case.expected_status == "insufficient_text":
            abs_total = 1
            if output is not None and output.status == "insufficient_text":
                abs_ok = 1

        faith = (
            precomputed_faithfulness
            if precomputed_faithfulness is not None
            else score_faithfulness_item(case, output, llm_client)
        )
        if output is not None and output.status == "ok":
            cov = score_coverage(output, case.key_facts)
            conc = score_conciseness(output)
        elif case.expected_status == "insufficient_text":
            cov = 1.0
            conc = 1.0
        else:
            cov = 0.0
            conc = 0.0

        if verbose:
            print(".", end="", flush=True)
        latency = time.perf_counter() - item_t0
        return (faith, cov, conc, schema_valid, abs_total, abs_ok, cost, latency)

    if max_workers > 1 and len(cases) > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            item_results = list(pool.map(_eval_one, cases))
    else:
        item_results = [_eval_one(c) for c in cases]

    faith_scores = [r[0] for r in item_results]
    cov_scores = [r[1] for r in item_results]
    concise_scores = [r[2] for r in item_results]
    valid_count = sum(1 for r in item_results if r[3])
    abstention_total = sum(r[4] for r in item_results)
    abstention_correct = sum(r[5] for r in item_results)
    total_cost = sum(r[6] for r in item_results)
    item_latencies = [r[7] for r in item_results]

    n = len(cases) or 1
    elapsed = time.perf_counter() - t_start
    if verbose:
        print(f" done ({elapsed:.1f}s, ${total_cost:.5f})", flush=True)
    return EvalExperimentResult(
        name=f"{llm_client.provider.model_name}:{prompt_version}:{mode_tag}",
        prompt_version=prompt_version,
        model=llm_client.provider.model_name,
        use_verify_graph=use_verify_graph,
        items=len(cases),
        faithfulness=round(sum(faith_scores) / n, 4),
        coverage=round(sum(cov_scores) / n, 4),
        conciseness=round(sum(concise_scores) / n, 4),
        schema_valid_rate=round(valid_count / n, 4),
        abstention_accuracy=round(
            abstention_correct / abstention_total if abstention_total else 1.0, 4
        ),
        avg_latency_s=round(sum(item_latencies) / n, 3),
        total_cost_usd=round(total_cost, 6),
    )


def format_comparison_table(results: list[EvalExperimentResult]) -> str:
    """Format experiment results as a Markdown comparison table."""
    lines = [
        "| Experiment | Faithfulness | Coverage | Conciseness "
        "| Schema Valid | Abstention | Avg Latency (s) | Cost (USD) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in results:
        lines.append(
            f"| {r.name} | {r.faithfulness:.1%} | {r.coverage:.1%} | {r.conciseness:.1%} | "
            f"{r.schema_valid_rate:.1%} | {r.abstention_accuracy:.1%} | "
            f"{r.avg_latency_s:.3f} | ${r.total_cost_usd:.5f} |"
        )
    return "\n".join(lines)


def run_eval_suite(
    models: list[str],
    prompts: list[str],
    split: str = "all",
    limit: int | None = None,
    offline: bool = False,
    save_to_db: bool = True,
    verbose: bool = False,
    cluster_threshold: float | None = None,
    max_workers: int | None = None,
) -> tuple[list[EvalExperimentResult], dict[str, float]]:
    """Run prompt/model/graph experiments and clustering evaluation."""
    settings = get_settings()
    cases = load_summary_dataset(split=split, limit=limit)
    pairs = load_clustering_pairs(split=split, limit=limit * 2 if limit else None)
    workers = max_workers if max_workers is not None else (1 if offline else 4)

    results: list[EvalExperimentResult] = []
    for model in models:
        if offline:
            provider = OfflineEvalLLMProvider(model_name=model)
            judge_prov = OfflineEvalLLMProvider(model_name="offline-judge")
        else:
            provider = OpenAIProvider(
                api_key=settings.llm_api_key,
                model=model,
                reasoning_effort=settings.llm_reasoning_effort,
            )  # type: ignore[assignment]
            judge_prov = OpenAIProvider(
                api_key=settings.llm_api_key,
                model=settings.llm_judge_model or model,
                reasoning_effort=settings.llm_reasoning_effort,
            )  # type: ignore[assignment]

        for prompt_ver in prompts:
            client = LLMClient(
                provider=provider,
                prompt_version=prompt_ver,
                judge_provider=judge_prov,
                max_input_chars=settings.llm_max_input_chars,
                sleep_fn=(lambda _: None) if offline else __import__("time").sleep,
            )
            results.append(
                run_summary_experiment(
                    cases=cases,
                    llm_client=client,
                    prompt_version=prompt_ver,
                    use_verify_graph=False,
                    verbose=verbose,
                    max_workers=workers,
                )
            )
            if prompt_ver == prompts[-1]:
                results.append(
                    run_summary_experiment(
                        cases=cases,
                        llm_client=client,
                        prompt_version=prompt_ver,
                        use_verify_graph=True,
                        verbose=verbose,
                        max_workers=workers,
                    )
                )

    embedder: EmbeddingClient = (
        OfflineBoWEmbedder()
        if offline
        else OpenAIEmbeddingClient(api_key=settings.llm_api_key, model=settings.embedding_model)
    )
    if verbose:
        print(f"Running clustering eval ({len(pairs)} pairs, split={split})...", flush=True)
    effective_threshold = (
        cluster_threshold
        if cluster_threshold is not None
        else (0.35 if offline else settings.cluster_similarity_threshold)
    )
    clustering_metrics = evaluate_clustering_pairs(
        pairs=pairs,
        embedder=embedder,
        threshold=effective_threshold,
    )

    if save_to_db:
        engine = build_engine(settings.database_url)
        if settings.database_url.startswith("sqlite"):
            init_db(engine)
        sf = create_session_factory(engine)
        with session_scope(sf) as session:
            for r in results:
                session.add(
                    EvalRun(
                        name=r.name,
                        dataset_version=f"summaries_v1:{split}",
                        prompt_version=r.prompt_version,
                        model=r.model,
                        metrics={
                            "use_verify_graph": r.use_verify_graph,
                            "items": r.items,
                            "faithfulness": r.faithfulness,
                            "coverage": r.coverage,
                            "conciseness": r.conciseness,
                            "schema_valid_rate": r.schema_valid_rate,
                            "abstention_accuracy": r.abstention_accuracy,
                            "avg_latency_s": r.avg_latency_s,
                            "total_cost_usd": r.total_cost_usd,
                        },
                    )
                )
            session.add(
                EvalRun(
                    name="clustering_pairs_v1",
                    dataset_version=f"clustering_pairs_v1:{split}",
                    prompt_version="n/a",
                    model=embedder.model_name,
                    metrics=clustering_metrics,
                )
            )

    return results, clustering_metrics


def tune_clustering_thresholds(
    pairs: list[ClusteringPair],
    embedder: EmbeddingClient,
    thresholds: list[float] | None = None,
) -> list[dict[str, float]]:
    """Embed pairs once and compute precision/recall/F1 across similarity thresholds."""
    sweep = thresholds or [0.65, 0.70, 0.72, 0.74, 0.76, 0.78, 0.80, 0.82, 0.85]
    texts_a = [build_embedding_text(p.title_a, p.text_a) for p in pairs]
    texts_b = [build_embedding_text(p.title_b, p.text_b) for p in pairs]
    vecs_a = embedder.embed_texts(texts_a)
    vecs_b = embedder.embed_texts(texts_b)
    sims = [cosine_similarity(va, vb) for va, vb in zip(vecs_a, vecs_b, strict=True)]

    rows: list[dict[str, float]] = []
    for th in sweep:
        tp = fp = fn = 0
        for pair, sim in zip(pairs, sims, strict=True):
            pred = sim >= th
            if pred and pair.same_story:
                tp += 1
            elif pred and not pair.same_story:
                fp += 1
            elif not pred and pair.same_story:
                fn += 1
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        rows.append(
            {
                "threshold": th,
                "tp": float(tp),
                "fp": float(fp),
                "fn": float(fn),
                "precision": round(prec, 4),
                "recall": round(rec, 4),
                "f1": round(f1, 4),
            }
        )
    return rows


def evaluate_rag_qa(
    offline: bool = False,
    limit: int | None = None,
) -> dict[str, float]:
    """Evaluate Archive RAG source hit rate, answer correctness, and abstention accuracy."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from newsdigest.db.models import Base

    settings = get_settings()
    archive_cases = load_summary_dataset(split="all")
    qa_cases = load_archive_qa_dataset(limit=limit)

    engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    sf = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    embedder: EmbeddingClient = (
        OfflineBoWEmbedder()
        if offline
        else OpenAIEmbeddingClient(api_key=settings.llm_api_key, model=settings.embedding_model)
    )
    provider = (
        OfflineEvalLLMProvider(model_name="offline-rag")
        if offline
        else OpenAIProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            reasoning_effort=settings.llm_reasoning_effort,
        )
    )
    llm_client = LLMClient(
        provider=provider,
        sleep_fn=(lambda _: None) if offline else __import__("time").sleep,
    )

    guid_to_db_id: dict[str, int] = {}
    with session_scope(sf) as session:
        user = User(id=1, email="eval@example.com", password_hash="h")
        session.add(user)
        session.flush()
        src = Source(user_id=1, name="Eval Archive", feed_url="https://eval.example/rss")
        session.add(src)
        session.flush()

        texts = [build_embedding_text(c.title, c.text) for c in archive_cases]
        vectors = embedder.embed_texts(texts)
        for c, vec in zip(archive_cases, vectors, strict=True):
            art = Article(
                source_id=src.id,
                guid=c.id,
                url=f"https://eval.example/{c.id}",
                canonical_url=f"https://eval.example/{c.id}",
                title=c.title,
                fetched_at=utc_now(),
                content_hash=c.id,
                extracted_text=c.text,
                extraction_status="ok",
                embedding=vec,
            )
            session.add(art)
            session.flush()
            guid_to_db_id[c.id] = art.id

    ans_total = ans_hit = ans_correct = 0
    unans_total = unans_abstained = 0
    with session_scope(sf) as session:
        for qa in qa_cases:
            res = ask_archive(
                session=session,
                user_id=1,
                question=qa.question,
                llm_client=llm_client,
                embedder=embedder,
                top_k=6,
            )
            if qa.answerable:
                ans_total += 1
                expected_art_id = (
                    guid_to_db_id.get(qa.expected_source_id) if qa.expected_source_id else None
                )
                retrieved_ids = [r.article_id for r in res.retrieved]
                if expected_art_id is not None and expected_art_id in retrieved_ids:
                    ans_hit += 1
                ans_low = res.answer.lower()
                if not res.abstained and all(k.lower() in ans_low for k in qa.expected_keywords):
                    ans_correct += 1
            else:
                unans_total += 1
                if res.abstained:
                    unans_abstained += 1

    return {
        "questions": float(len(qa_cases)),
        "source_hit_rate": round(ans_hit / ans_total if ans_total else 0.0, 4),
        "answer_correctness": round(ans_correct / ans_total if ans_total else 0.0, 4),
        "abstention_accuracy": round(unans_abstained / unans_total if unans_total else 0.0, 4),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run summarization and clustering evals.")
    parser.add_argument("--models", default="gpt-6-luna,gpt-5.4-nano")
    parser.add_argument("--prompts", default="summary_v1,summary_v2")
    parser.add_argument("--split", choices=["dev", "held_out", "all"], default="held_out")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--offline", action="store_true", help="Run $0 offline FakeLLM eval.")
    parser.add_argument("--no-save", action="store_true", help="Do not write to eval_runs table.")
    parser.add_argument(
        "--tune-clustering",
        action="store_true",
        help="Embed clustering pairs once and sweep similarity thresholds (defaults to dev split).",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=None,
        help="Override clustering cosine threshold when evaluating.",
    )
    parser.add_argument(
        "--eval-rag",
        action="store_true",
        help="Evaluate Archive Q&A source hit rate, correctness, and abstention.",
    )
    args = parser.parse_args()

    if args.eval_rag:
        rag_metrics = evaluate_rag_qa(offline=args.offline, limit=args.limit)
        print("\n=== Archive Q&A Evaluation ===")
        print(json.dumps(rag_metrics, indent=2))
        return

    if args.tune_clustering:
        settings = get_settings()
        tune_split = "dev" if args.split == "held_out" else args.split
        pairs = load_clustering_pairs(split=tune_split, limit=args.limit)
        embedder: EmbeddingClient = (
            OfflineBoWEmbedder()
            if args.offline
            else OpenAIEmbeddingClient(api_key=settings.llm_api_key, model=settings.embedding_model)
        )
        rows = tune_clustering_thresholds(pairs=pairs, embedder=embedder)
        print(
            f"\n=== Clustering Threshold Sweep "
            f"({len(pairs)} {tune_split} pairs, {embedder.model_name}) ==="
        )
        print("| Threshold | TP | FP | FN | Precision | Recall | F1 |")
        print("|---:|---:|---:|---:|---:|---:|---:|")
        for r in rows:
            print(
                f"| {r['threshold']:.2f} | {int(r['tp'])} | {int(r['fp'])} | {int(r['fn'])} | "
                f"{r['precision']:.1%} | {r['recall']:.1%} | {r['f1']:.1%} |"
            )
        return

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    prompts = [p.strip() for p in args.prompts.split(",") if p.strip()]
    if args.offline and args.models == "gpt-6-luna,gpt-5.4-nano":
        models = ["offline-model-a", "offline-model-b"]

    results, cluster_metrics = run_eval_suite(
        models=models,
        prompts=prompts,
        split=args.split,
        limit=args.limit,
        offline=args.offline,
        save_to_db=not args.no_save,
        verbose=True,
        cluster_threshold=args.threshold,
    )
    print("\n=== Summarization Evaluation ===")
    print(format_comparison_table(results))
    print("\n=== Clustering Evaluation ===")
    print(json.dumps(cluster_metrics, indent=2))


if __name__ == "__main__":
    main()
