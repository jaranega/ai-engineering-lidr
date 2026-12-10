"""Embedding ingestion endpoint: HTTP validation and error mapping only."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.embedding_pipeline.schemas import IngestRequest, IngestResponse
from app.embedding_pipeline.service import (
    ChunkTooLongError,
    EmbeddingFailedError,
    EmbeddingPipeline,
    EmbeddingsUnavailableError,
    get_embedding_pipeline,
)

router = APIRouter(prefix="/embeddings", tags=["embeddings"])


@router.post(
    "/ingest",
    summary="Chunk and embed budgets (vectors are not persisted)",
    response_model=IngestResponse,
    responses={
        422: {"description": "Invalid body, or a chunk exceeds the model input limit."},
        500: {"description": "The embeddings API failed."},
        503: {"description": "Embeddings are unavailable (no OpenAI key configured)."},
    },
)
def ingest_embeddings(
    body: IngestRequest,
    pipeline: Annotated[EmbeddingPipeline, Depends(get_embedding_pipeline)],
) -> IngestResponse:
    try:
        return pipeline.ingest(body)
    except ChunkTooLongError as exc:
        raise HTTPException(
            422,
            detail={
                "reason": "chunk_too_long",
                "chunk_id": exc.chunk_id,
                "token_count": exc.token_count,
                "max_tokens": exc.max_tokens,
            },
        ) from None
    except EmbeddingsUnavailableError:
        raise HTTPException(503, detail={"reason": "embeddings_unavailable"}) from None
    except EmbeddingFailedError:
        raise HTTPException(
            500,
            detail={"reason": "embedding_failed", "message": "Embedding generation failed."},
        ) from None
