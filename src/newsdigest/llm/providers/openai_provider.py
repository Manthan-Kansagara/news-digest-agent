"""OpenAI provider implementing LLMProvider."""

from typing import Any, Literal, cast

import openai
from openai.types.shared import ReasoningEffort

from newsdigest.llm.client import LLMProviderError, RateLimitError, RawCompletion

# USD per 1M tokens (input, output) for cost estimation in job logs.
OPENAI_PRICE_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-6-luna": (0.10, 0.50),
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-5.4-nano": (0.05, 0.40),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60),
}

_VALID_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """Compute approximate USD cost from token counts."""
    in_rate, out_rate = OPENAI_PRICE_PER_1M.get(model, (0.10, 0.50))
    return (input_tokens * in_rate + output_tokens * out_rate) / 1_000_000


def _supports_reasoning_effort(model: str) -> bool:
    low = model.lower()
    return low.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))


class OpenAIProvider:
    """Calls OpenAI Chat Completions API in JSON object mode."""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-6-luna",
        reasoning_effort: str = "low",
        timeout: float = 30.0,
    ) -> None:
        if not api_key:
            raise ValueError("LLM_API_KEY must be set to use OpenAIProvider")
        self.model_name = model
        self.reasoning_effort = reasoning_effort if reasoning_effort in _VALID_EFFORTS else "low"
        self._client = openai.OpenAI(api_key=api_key, timeout=timeout)

    def complete_json(self, system_prompt: str, user_prompt: str) -> RawCompletion:
        kwargs: dict[str, Any] = {
            "model": self.model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "response_format": {"type": "json_object"},
        }
        if _supports_reasoning_effort(self.model_name):
            effort = cast(
                Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"],
                self.reasoning_effort,
            )
            kwargs["reasoning_effort"] = cast(ReasoningEffort, effort)

        try:
            response = self._client.chat.completions.create(**kwargs)
        except openai.BadRequestError as exc:
            # Fallback if a specific snapshot rejects reasoning_effort
            if "reasoning_effort" in str(exc) and "reasoning_effort" in kwargs:
                kwargs.pop("reasoning_effort")
                try:
                    response = self._client.chat.completions.create(**kwargs)
                except openai.RateLimitError as retry_rl:
                    raise RateLimitError(str(retry_rl)) from retry_rl
                except openai.OpenAIError as retry_err:
                    raise LLMProviderError(str(retry_err)) from retry_err
            else:
                raise LLMProviderError(str(exc)) from exc
        except openai.RateLimitError as exc:
            raise RateLimitError(str(exc)) from exc
        except openai.OpenAIError as exc:
            raise LLMProviderError(str(exc)) from exc

        raw_text = response.choices[0].message.content or ""
        usage = response.usage
        in_tok = int(usage.prompt_tokens) if usage and usage.prompt_tokens else 0
        out_tok = int(usage.completion_tokens) if usage and usage.completion_tokens else 0
        return RawCompletion(
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_estimate=estimate_cost(self.model_name, in_tok, out_tok),
        )
