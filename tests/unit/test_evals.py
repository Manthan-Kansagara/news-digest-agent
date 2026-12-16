"""Unit tests for golden datasets and offline evaluation harness."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from newsdigest.db.models import EvalRun
from newsdigest.evals.judges import load_clustering_pairs, load_summary_dataset
from newsdigest.evals.run_eval import format_comparison_table, run_eval_suite


def test_datasets_have_expected_sizes_and_held_out_split() -> None:
    all_cases = load_summary_dataset(split="all")
    dev_cases = load_summary_dataset(split="dev")
    held_out = load_summary_dataset(split="held_out")
    pairs = load_clustering_pairs()

    assert len(all_cases) == 40
    assert len(dev_cases) == 32
    assert len(held_out) == 8
    assert len(pairs) == 50


def test_offline_eval_suite_runs_and_improves_v1_to_v2(
    db_session_factory: sessionmaker[Session],
) -> None:
    results, cluster_metrics = run_eval_suite(
        models=["offline-a", "offline-b"],
        prompts=["summary_v1", "summary_v2"],
        split="all",
        offline=True,
        save_to_db=False,
    )

    assert len(results) == 6
    v1 = results[0]
    v2_graph = results[2]
    assert v2_graph.faithfulness > v1.faithfulness
    assert v2_graph.abstention_accuracy == 1.0
    assert cluster_metrics["precision"] >= 0.90

    table = format_comparison_table(results)
    assert "offline-a:summary_v2:graph+verify" in table

    # Also check EvalRun persistence shape
    with db_session_factory() as session:
        session.add(
            EvalRun(
                name=v2_graph.name,
                dataset_version="summaries_v1:all",
                prompt_version=v2_graph.prompt_version,
                model=v2_graph.model,
                metrics={"faithfulness": v2_graph.faithfulness},
            )
        )
        session.commit()
        rows = session.scalars(select(EvalRun)).all()
        assert len(rows) == 1
