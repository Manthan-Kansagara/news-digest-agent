"""Embedding interface and OpenAI embeddings provider for story grouping."""

from typing import Protocol

import openai


class EmbeddingClient(Protocol):
    """Generates dense vector embeddings for text snippets."""

    model_name: str

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts into float vectors."""
        ...


def build_embedding_text(title: str, extracted_text: str | None) -> str:
    """Combine article title and first meaningful paragraph for story clustering."""
    clean_title = " ".join(title.split())
    if not extracted_text:
        return clean_title
    paragraphs = [p.strip() for p in extracted_text.splitlines() if len(p.strip()) >= 40]
    first_para = paragraphs[0] if paragraphs else extracted_text[:400].strip()
    return f"{clean_title}\n\n{first_para[:600]}"


class OpenAIEmbeddingClient:
    """OpenAI text-embedding-3-small client."""

    def __init__(
        self,
        api_key: str,
        model: str = "text-embedding-3-small",
    ) -> None:
        if not api_key:
            raise ValueError("LLM_API_KEY must be set for OpenAIEmbeddingClient")
        self.model_name = model
        self._client = openai.OpenAI(api_key=api_key)

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = self._client.embeddings.create(model=self.model_name, input=texts)
        ordered = sorted(response.data, key=lambda item: item.index)
        return [list(item.embedding) for item in ordered]
