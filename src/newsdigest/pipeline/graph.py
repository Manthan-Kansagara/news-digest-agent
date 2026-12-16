"""LangGraph summarization pipeline with faithfulness verification and retry."""

import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from newsdigest.llm.client import LLMClient, SummaryGenerationError
from newsdigest.llm.schemas import ArticleInput, JudgeResult, SummaryResult
from newsdigest.observability.tracing import DigestTracer

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


class SummaryGraphState(TypedDict):
    """Mutable state carried across LangGraph nodes for one article."""

    article: ArticleInput
    style: str
    prompt_version: str
    retry_prompt_version: str
    retry_count: int
    max_retries: int
    faithfulness_threshold: float
    summary_result: SummaryResult | None
    judge_result: JudgeResult | None
    status: str
    extractive_snippet: str
    input_tokens: int
    output_tokens: int
    cost_estimate: float


def extract_extractive_snippet(text: str | None, max_chars: int = 240) -> str:
    """Return the first 1-2 factual sentences from source text as a non-AI fallback."""
    if not text or not text.strip():
        return ""
    clean = " ".join(text.split())
    sentences = _SENTENCE_SPLIT_RE.split(clean)
    picked: list[str] = []
    total = 0
    for sentence in sentences:
        if not sentence:
            continue
        if picked and total + len(sentence) + 1 > max_chars:
            break
        picked.append(sentence)
        total += len(sentence) + 1
        if len(picked) >= 2:
            break
    snippet = " ".join(picked)
    if len(snippet) > max_chars:
        snippet = snippet[: max_chars - 3].rstrip() + "..."
    return snippet


def build_summary_graph(
    llm_client: LLMClient,
    tracer: DigestTracer | None = None,
    verify: bool = True,
) -> Any:
    """Compile a LangGraph workflow: summarize -> verify -> (pass | retry | fallback)."""
    active_tracer = tracer or DigestTracer()

    def summarize_node(state: SummaryGraphState) -> dict[str, Any]:
        is_retry = state["retry_count"] > 0
        prompt_ver = state["retry_prompt_version"] if is_retry else state["prompt_version"]

        with active_tracer.span(
            "summarize",
            as_type="generation",
            input_data={
                "title": state["article"].title,
                "source": state["article"].source_name,
                "text_chars": len(state["article"].text),
            },
            metadata={
                "model": llm_client.provider.model_name,
                "prompt_version": prompt_ver,
                "retry_count": state["retry_count"],
            },
        ) as span:
            try:
                res = llm_client.summarize(
                    state["article"],
                    style=state["style"],
                    prompt_version_override=prompt_ver,
                )
            except SummaryGenerationError as exc:
                span.set_io(output_data={"error": str(exc), "status": "failed"})
                return {"status": "failed"}

            in_tok = state["input_tokens"] + res.input_tokens
            out_tok = state["output_tokens"] + res.output_tokens
            cost = state["cost_estimate"] + res.cost_estimate
            span.set_generation(
                model=res.model,
                version=res.prompt_version,
                input_tokens=res.input_tokens,
                output_tokens=res.output_tokens,
                cost_usd=res.cost_estimate,
                output_data=res.output.model_dump(),
                metadata={"summary_status": res.output.status},
            )
            if res.output.status == "insufficient_text":
                return {
                    "summary_result": res,
                    "status": "insufficient_text",
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "cost_estimate": cost,
                }
            return {
                "summary_result": res,
                "status": "summarized",
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_estimate": cost,
            }

    def verify_node(state: SummaryGraphState) -> dict[str, Any]:
        summary_res = state["summary_result"]
        if summary_res is None:
            return {"status": "failed"}

        if not verify:
            return {"status": "ok"}

        with active_tracer.span(
            "verify",
            as_type="generation",
            input_data={
                "headline": summary_res.output.headline,
                "bullets": summary_res.output.bullets,
            },
            metadata={"judge_model": llm_client.judge_provider.model_name},
        ) as span:
            try:
                judge_res = llm_client.judge_faithfulness(
                    article_text=state["article"].text,
                    summary=summary_res.output,
                )
            except SummaryGenerationError as exc:
                span.set_io(output_data={"error": str(exc), "verdict": "fail"})
                return {"status": "rejected", "retry_count": state["retry_count"] + 1}

            in_tok = state["input_tokens"] + judge_res.input_tokens
            out_tok = state["output_tokens"] + judge_res.output_tokens
            cost = state["cost_estimate"] + judge_res.cost_estimate
            score = judge_res.output.score
            passed = (
                judge_res.output.verdict == "pass"
                and score >= state["faithfulness_threshold"]
            )
            span.set_generation(
                model=judge_res.model,
                version=llm_client.judge_prompt_version,
                input_tokens=judge_res.input_tokens,
                output_tokens=judge_res.output_tokens,
                cost_usd=judge_res.cost_estimate,
                output_data=judge_res.output.model_dump(),
                metadata={
                    "faithfulness_score": score,
                    "verdict": judge_res.output.verdict,
                    "passed": passed,
                },
            )
            active_tracer.score_trace("faithfulness", score)

            if passed:
                return {
                    "judge_result": judge_res,
                    "status": "ok",
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "cost_estimate": cost,
                }

            return {
                "judge_result": judge_res,
                "status": "rejected",
                "retry_count": state["retry_count"] + 1,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cost_estimate": cost,
            }

    def fallback_node(state: SummaryGraphState) -> dict[str, Any]:
        snippet = extract_extractive_snippet(state["article"].text)
        final_status = state["status"]
        if final_status not in {"insufficient_text", "failed"}:
            final_status = "rejected"
        return {
            "status": final_status,
            "extractive_snippet": snippet,
        }

    def route_after_summarize(
        state: SummaryGraphState,
    ) -> Literal["verify_node", "fallback_node"]:
        if state["status"] in {"failed", "insufficient_text"}:
            return "fallback_node"
        return "verify_node"

    def route_after_verify(
        state: SummaryGraphState,
    ) -> Literal["summarize_node", "fallback_node", "__end__"]:
        if state["status"] == "ok":
            return "__end__"
        if state["retry_count"] <= state["max_retries"]:
            return "summarize_node"
        return "fallback_node"

    workflow = StateGraph(SummaryGraphState)
    workflow.add_node("summarize_node", summarize_node)
    workflow.add_node("verify_node", verify_node)
    workflow.add_node("fallback_node", fallback_node)

    workflow.add_edge(START, "summarize_node")
    workflow.add_conditional_edges(
        "summarize_node",
        route_after_summarize,
        {"verify_node": "verify_node", "fallback_node": "fallback_node"},
    )
    workflow.add_conditional_edges(
        "verify_node",
        route_after_verify,
        {
            "summarize_node": "summarize_node",
            "fallback_node": "fallback_node",
            "__end__": END,
        },
    )
    workflow.add_edge("fallback_node", END)
    return workflow.compile()


def run_summary_graph(
    graph: Any,
    article: ArticleInput,
    style: str = "concise",
    prompt_version: str = "summary_v2",
    retry_prompt_version: str = "summary_v2",
    max_retries: int = 1,
    faithfulness_threshold: float = 0.75,
) -> SummaryGraphState:
    """Execute the compiled LangGraph summarization flow for one article."""
    initial_state: SummaryGraphState = {
        "article": article,
        "style": style,
        "prompt_version": prompt_version,
        "retry_prompt_version": retry_prompt_version,
        "retry_count": 0,
        "max_retries": max_retries,
        "faithfulness_threshold": faithfulness_threshold,
        "summary_result": None,
        "judge_result": None,
        "status": "pending",
        "extractive_snippet": "",
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_estimate": 0.0,
    }
    result: SummaryGraphState = graph.invoke(initial_state)
    return result
