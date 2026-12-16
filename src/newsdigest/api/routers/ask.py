"""Archive Q&A endpoint powered by hybrid RAG with citations and abstention."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from newsdigest.api.deps import get_app_settings, get_current_user, get_db
from newsdigest.api.schemas import AskCitationOut, AskRequest, AskResponse
from newsdigest.config import Settings
from newsdigest.db.models import User
from newsdigest.llm.client import LLMClient
from newsdigest.llm.embeddings import EmbeddingClient, OpenAIEmbeddingClient
from newsdigest.llm.providers.openai_provider import OpenAIProvider
from newsdigest.pipeline.rag import ask_archive

router = APIRouter(tags=["ask"])


@router.post("/ask", response_model=AskResponse)
def ask_archive_endpoint(
    payload: AskRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> AskResponse:
    """Answer a question grounded in the authenticated user's news archive."""
    llm_client: LLMClient | None = getattr(request.app.state, "llm_client", None)
    if llm_client is None:
        provider = OpenAIProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
            reasoning_effort=settings.llm_reasoning_effort,
        )
        llm_client = LLMClient(provider=provider, max_input_chars=settings.llm_max_input_chars)

    embedder: EmbeddingClient | None = getattr(request.app.state, "embedder", None)
    if embedder is None and settings.llm_api_key:
        embedder = OpenAIEmbeddingClient(
            api_key=settings.llm_api_key,
            model=settings.embedding_model,
        )

    res = ask_archive(
        session=db,
        user_id=current_user.id,
        question=payload.question,
        llm_client=llm_client,
        embedder=embedder,
        top_k=settings.rag_top_k,
    )
    return AskResponse(
        abstained=res.abstained,
        answer=res.answer,
        citations=[
            AskCitationOut(
                article_id=c.article_id,
                title=c.title,
                url=c.url,
                source_name=c.source_name,
            )
            for c in res.citations
        ],
    )
