"""Provider-agnostic LLM client with schema retry, 429 backoff, and faithfulness judging."""

import json
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from pydantic import ValidationError

from newsdigest.llm.schemas import (
    ArchiveAnswerOutput,
    ArchiveAnswerResult,
    ArticleInput,
    JudgeOutput,
    JudgeResult,
    SummaryOutput,
    SummaryResult,
)

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"


class RateLimitError(Exception):
    """Raised when an LLM provider returns HTTP 429 or hits a quota limit."""


class LLMProviderError(Exception):
    """Raised on non-retryable LLM provider errors."""


class SummaryGenerationError(Exception):
    """Raised when summarization or judging fails after retries."""


@dataclass(slots=True)
class RawCompletion:
    """Raw JSON string and token usage returned by a provider."""

    raw_text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0


class LLMProvider(Protocol):
    """Low-level chat completion contract implemented per vendor."""

    model_name: str

    def complete_json(self, system_prompt: str, user_prompt: str) -> RawCompletion:
        """Send system + user messages and return raw JSON text + token counts."""
        ...


def load_prompt(version: str = "summary_v1") -> str:
    """Load a versioned system prompt markdown file."""
    path = PROMPTS_DIR / f"{version}.md"
    if not path.exists():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


def _sanitize_article_text(text: str, max_chars: int) -> str:
    """Truncate long articles and neutralize XML-like delimiter tags."""
    safe = (
        text.replace("</article>", "[/article]")
        .replace("<article>", "[article]")
        .replace("</summary>", "[/summary]")
        .replace("<summary>", "[summary]")
    )
    if len(safe) > max_chars:
        safe = safe[:max_chars] + "\n...[truncated]"
    return safe


def build_user_prompt(article: ArticleInput, style: str, max_chars: int) -> str:
    """Format article data inside <article> tags so it stays separated from instructions."""
    safe_text = _sanitize_article_text(article.text, max_chars=max_chars)
    safe_title = article.title.replace("</article>", "[/article]")
    return (
        f"Style: {style}\n"
        "<article>\n"
        f"Title: {safe_title}\n"
        f"Source: {article.source_name}\n"
        f"Published: {article.published_at}\n"
        f"Text: {safe_text}\n"
        "</article>"
    )


def build_judge_prompt(article_text: str, summary: SummaryOutput, max_chars: int) -> str:
    """Format source article and candidate summary inside distinct XML delimiters."""
    safe_article = _sanitize_article_text(article_text, max_chars=max_chars)
    bullets_block = "\n".join(f"- {b}" for b in summary.bullets)
    summary_block = (
        f"Headline: {summary.headline}\n"
        f"Bullets:\n{bullets_block}\n"
        f"Why it matters: {summary.why_it_matters}"
    ).replace("</summary>", "[/summary]")
    return (
        f"<article>\n{safe_article}\n</article>\n\n"
        f"<summary>\n{summary_block}\n</summary>"
    )


def _extract_json_object(raw_text: str) -> str:
    """Strip optional markdown code fences if a model wraps its JSON."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


class LLMClient:
    """High-level summarizer & judge with 429 backoff and Pydantic schema validation."""

    def __init__(
        self,
        provider: LLMProvider,
        prompt_version: str = "summary_v1",
        judge_provider: LLMProvider | None = None,
        judge_prompt_version: str = "judge_v1",
        rag_prompt_version: str = "rag_answer_v1",
        max_input_chars: int = 12000,
        max_rate_limit_retries: int = 3,
        base_backoff_seconds: float = 1.5,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.provider = provider
        self.prompt_version = prompt_version
        self.system_prompt = load_prompt(prompt_version)
        self.judge_provider = judge_provider or provider
        self.judge_prompt_version = judge_prompt_version
        self.judge_system_prompt = load_prompt(judge_prompt_version)
        self.rag_prompt_version = rag_prompt_version
        self.rag_system_prompt = load_prompt(rag_prompt_version)
        self.max_input_chars = max_input_chars
        self.max_rate_limit_retries = max_rate_limit_retries
        self.base_backoff_seconds = base_backoff_seconds
        self.sleep_fn = sleep_fn

    def _call_with_backoff(
        self,
        provider: LLMProvider,
        system_prompt: str,
        user_prompt: str,
    ) -> RawCompletion:
        """Call provider and retry with exponential backoff + jitter on 429s."""
        last_error: Exception | None = None
        for attempt in range(self.max_rate_limit_retries + 1):
            try:
                return provider.complete_json(system_prompt, user_prompt)
            except RateLimitError as exc:
                last_error = exc
                if attempt == self.max_rate_limit_retries:
                    break
                delay = self.base_backoff_seconds * (2**attempt) + random.uniform(0.1, 0.7)
                logger.warning(
                    "LLM rate-limited (429), retrying in %.2fs (attempt %d/%d)",
                    delay,
                    attempt + 1,
                    self.max_rate_limit_retries,
                )
                self.sleep_fn(delay)
        raise SummaryGenerationError(f"Rate limit persisted after retries: {last_error}")

    def summarize(
        self,
        article: ArticleInput,
        style: str = "concise",
        prompt_version_override: str | None = None,
    ) -> SummaryResult:
        """Summarize an article into a validated SummaryOutput (1 schema-retry on failure)."""
        active_version = prompt_version_override or self.prompt_version
        active_system_prompt = (
            load_prompt(active_version)
            if prompt_version_override
            else self.system_prompt
        )

        user_prompt = build_user_prompt(article, style=style, max_chars=self.max_input_chars)
        total_in = 0
        total_out = 0
        total_cost = 0.0
        last_validation_error = ""

        for attempt in range(2):
            prompt = user_prompt
            if attempt == 1 and last_validation_error:
                prompt = (
                    f"{user_prompt}\n\n"
                    "Your previous JSON failed validation with this error:\n"
                    f"{last_validation_error}\n"
                    "Fix the JSON and return ONLY valid JSON matching the schema."
                )

            completion = self._call_with_backoff(self.provider, active_system_prompt, prompt)
            total_in += completion.input_tokens
            total_out += completion.output_tokens
            total_cost += completion.cost_estimate

            try:
                json_text = _extract_json_object(completion.raw_text)
                parsed = SummaryOutput.model_validate_json(json_text)
                return SummaryResult(
                    output=parsed,
                    model=self.provider.model_name,
                    prompt_version=active_version,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cost_estimate=total_cost,
                )
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_validation_error = str(exc)
                logger.warning(
                    "LLM JSON validation failed (attempt %d/2): %s",
                    attempt + 1,
                    last_validation_error,
                )

        raise SummaryGenerationError(
            f"Summary schema validation failed twice: {last_validation_error}"
        )

    def judge_faithfulness(self, article_text: str, summary: SummaryOutput) -> JudgeResult:
        """Verify each claim in a candidate summary against the source article."""
        user_prompt = build_judge_prompt(
            article_text=article_text,
            summary=summary,
            max_chars=self.max_input_chars,
        )
        total_in = 0
        total_out = 0
        total_cost = 0.0
        last_error = ""

        for attempt in range(2):
            prompt = user_prompt
            if attempt == 1 and last_error:
                prompt = (
                    f"{user_prompt}\n\n"
                    "Your previous JSON failed validation:\n"
                    f"{last_error}\n"
                    "Return ONLY valid JSON matching the judge schema."
                )

            completion = self._call_with_backoff(
                self.judge_provider, self.judge_system_prompt, prompt
            )
            total_in += completion.input_tokens
            total_out += completion.output_tokens
            total_cost += completion.cost_estimate

            try:
                json_text = _extract_json_object(completion.raw_text)
                parsed = JudgeOutput.model_validate_json(json_text)
                return JudgeResult(
                    output=parsed,
                    model=self.judge_provider.model_name,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cost_estimate=total_cost,
                )
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)

        raise SummaryGenerationError(f"Judge schema validation failed twice: {last_error}")

    def answer_from_archive(
        self,
        question: str,
        context_items: list[dict[str, str | int]],
    ) -> ArchiveAnswerResult:
        """Answer a user question strictly from retrieved archive context with citations."""
        safe_q = question.replace("</question>", "[/question]").strip()
        blocks: list[str] = []
        for item in context_items:
            snippet = _sanitize_article_text(str(item.get("snippet", "")), max_chars=1800)
            blocks.append(
                f"[id={item['article_id']}] Source: {item['source_name']} | "
                f"Title: {item['title']}\n{snippet}"
            )
        context_text = "\n\n---\n\n".join(blocks)
        user_prompt = (
            f"<question>\n{safe_q}\n</question>\n\n"
            f"<context>\n{context_text}\n</context>"
        )

        total_in = 0
        total_out = 0
        total_cost = 0.0
        last_error = ""
        for attempt in range(2):
            prompt = user_prompt
            if attempt == 1 and last_error:
                prompt = (
                    f"{user_prompt}\n\nPrevious JSON failed validation: {last_error}\n"
                    "Return ONLY valid JSON matching the schema."
                )
            completion = self._call_with_backoff(self.provider, self.rag_system_prompt, prompt)
            total_in += completion.input_tokens
            total_out += completion.output_tokens
            total_cost += completion.cost_estimate
            try:
                parsed = ArchiveAnswerOutput.model_validate_json(
                    _extract_json_object(completion.raw_text)
                )
                return ArchiveAnswerResult(
                    output=parsed,
                    model=self.provider.model_name,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cost_estimate=total_cost,
                )
            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = str(exc)

        raise SummaryGenerationError(f"Archive RAG validation failed twice: {last_error}")
