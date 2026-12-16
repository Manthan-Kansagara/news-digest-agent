"""Input and structured output schemas for article summarization and judging."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, model_validator


@dataclass(slots=True)
class ArticleInput:
    """Data passed to the summarizer for one article."""

    title: str
    source_name: str
    published_at: str
    text: str


class SummaryOutput(BaseModel):
    """Strict JSON schema expected from the LLM."""

    status: Literal["ok", "insufficient_text"]
    headline: str = Field(default="", max_length=90)
    bullets: list[str] = Field(default_factory=list, max_length=3)
    why_it_matters: str = ""
    topics: list[str] = Field(default_factory=list, max_length=3)
    importance: int = Field(default=1, ge=1, le=5)

    @model_validator(mode="after")
    def validate_ok_fields(self) -> "SummaryOutput":
        """Require headline and 1-3 bullets when status is 'ok'."""
        self.topics = [t.strip().lower() for t in self.topics if t.strip()][:3]
        self.bullets = [b.strip() for b in self.bullets if b.strip()][:3]
        self.headline = self.headline.strip()
        self.why_it_matters = self.why_it_matters.strip()

        if self.status == "ok":
            if not self.headline:
                raise ValueError("headline must be non-empty when status is 'ok'")
            if not (1 <= len(self.bullets) <= 3):
                raise ValueError("bullets must contain 1 to 3 items when status is 'ok'")
        return self


@dataclass(slots=True)
class SummaryResult:
    """Validated summary together with token and cost metadata."""

    output: SummaryOutput
    model: str
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0


class ClaimVerdict(BaseModel):
    """Faithfulness check for one extracted claim."""

    claim: str
    supported: bool
    reason: str = ""


class JudgeOutput(BaseModel):
    """Structured faithfulness evaluation returned by the judge LLM."""

    claims: list[ClaimVerdict] = Field(default_factory=list)
    score: float = Field(ge=0.0, le=1.0)
    verdict: Literal["pass", "fail"]


@dataclass(slots=True)
class JudgeResult:
    """Validated judge result with token usage and cost."""

    output: JudgeOutput
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0


class ArchiveAnswerOutput(BaseModel):
    """Structured RAG response with strict abstention and citation IDs."""

    abstained: bool
    answer: str
    cited_ids: list[int] = Field(default_factory=list)


@dataclass(slots=True)
class ArchiveAnswerResult:
    """Validated Archive Q&A result with token usage and cost."""

    output: ArchiveAnswerOutput
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_estimate: float = 0.0
