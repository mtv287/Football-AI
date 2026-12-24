"""Football chatbot endpoint backed by the local Ollama model (with optional RAG grounding)."""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import MAX_CHAT_CHARS, MAX_CHAT_MESSAGES
from app.intelligence.grounding import GroundedChatResult, fit_chat_messages_to_budget
from app.intelligence.rag import RetrievalScope
from app.services.limiter import QueueFullError, QueueTimeoutError
from app.services.ollama_client import OllamaResponseError, OllamaUnavailableError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["chat"])


class ChatMessage(BaseModel):
    # Clients may not send "system" turns: the system prompt is server-controlled.
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_CHAT_CHARS)

    @field_validator("content")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("content must not be blank")
        return value


class ChatScopeInput(BaseModel):
    league_id: str | None = Field(default=None, min_length=1, max_length=128)
    team_id: str | None = Field(default=None, min_length=1, max_length=128)
    player_id: str | None = Field(default=None, min_length=1, max_length=128)
    match_id: str | None = Field(default=None, min_length=1, max_length=128)
    job_id: UUID | None = None
    source_name: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("league_id", "team_id", "player_id", "match_id", "source_name")
    @classmethod
    def _strip_non_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("scope identifier must not be blank")
        return cleaned

    def to_retrieval_scope(self) -> RetrievalScope:
        return RetrievalScope(
            league_id=self.league_id,
            team_id=self.team_id,
            player_id=self.player_id,
            match_id=self.match_id,
            job_id=str(self.job_id) if self.job_id is not None else None,
            source_name=self.source_name,
        )


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_CHAT_MESSAGES)
    grounding: bool = False
    scope: ChatScopeInput | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode="after")
    def _last_message_is_user(self) -> ChatRequest:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must have role 'user'")
        return self


class ChatUsage(BaseModel):
    prompt_tokens: int | None
    completion_tokens: int | None
    tokens_per_second: float | None
    llm_duration_ms: float | None
    request_duration_ms: float


class ChatResponse(BaseModel):
    reply: str
    model: str
    # Distinguishes AI interpretation from measured data (project rule).
    source: Literal["llm_generated", "abstained"] = "llm_generated"
    grounded: bool = False
    abstained: bool = False
    abstention_reason: str | None = None
    citations: list[dict[str, Any]] = Field(default_factory=list)
    grounding_warnings: list[str] = Field(default_factory=list)
    usage: ChatUsage


def check_chat_limits(messages: Sequence[ChatMessage], request: Request) -> None:
    """Enforce configured per-request chat count and character ceilings."""
    settings = request.app.state.settings
    errors = []
    if len(messages) > settings.chat_max_messages:
        errors.append(f"at most {settings.chat_max_messages} messages allowed")
    if any(len(m.content) > settings.chat_max_chars for m in messages):
        errors.append(f"each message must be at most {settings.chat_max_chars} characters")
    if sum(len(m.content) for m in messages) > settings.chat_max_total_chars:
        errors.append(f"total content must be at most {settings.chat_max_total_chars} characters")
    if errors:
        raise HTTPException(status_code=422, detail=errors)


async def execute_grounded_chat(
    messages: Sequence[ChatMessage],
    *,
    scope: ChatScopeInput | None,
    top_k: int | None,
    request: Request,
) -> GroundedChatResult:
    """Shared grounded chat runner with uniform 429/502/503 HTTP error mapping."""
    check_chat_limits(messages, request)
    retrieval_scope = scope.to_retrieval_scope() if scope is not None else RetrievalScope()
    raw_messages = [m.model_dump() for m in messages]
    try:
        return await request.app.state.grounded_chat.chat(
            raw_messages, scope=retrieval_scope, top_k=top_k
        )
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(status_code=429, detail="LLM is busy, retry shortly") from exc
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Ollama is not reachable. Is the Ollama app running?"
        ) from exc
    except OllamaResponseError as exc:
        logger.warning("Grounded chat Ollama error: %s", exc)
        raise HTTPException(status_code=502, detail="Ollama returned an upstream error") from exc


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request) -> ChatResponse:
    if req.grounding:
        g_res = await execute_grounded_chat(
            req.messages, scope=req.scope, top_k=req.top_k, request=request
        )
        return ChatResponse(
            reply=g_res.reply,
            model=g_res.model,
            source=g_res.source,
            grounded=True,
            abstained=g_res.abstained,
            abstention_reason=g_res.abstention_reason,
            citations=list(g_res.citations),
            grounding_warnings=list(g_res.grounding_warnings),
            usage=ChatUsage(
                prompt_tokens=g_res.usage.prompt_tokens,
                completion_tokens=g_res.usage.completion_tokens,
                tokens_per_second=g_res.usage.tokens_per_second,
                llm_duration_ms=g_res.usage.llm_duration_ms,
                request_duration_ms=g_res.usage.request_duration_ms,
            ),
        )

    check_chat_limits(req.messages, request)
    state = request.app.state
    raw_messages = [m.model_dump() for m in req.messages]
    messages = fit_chat_messages_to_budget(
        system_prompt=state.settings.chat_system_prompt,
        messages=raw_messages,
        num_ctx=state.settings.ollama_num_ctx,
        num_predict=state.settings.ollama_num_predict,
        max_history_turns=state.settings.chat_max_messages,
    )

    started = time.perf_counter()
    try:
        async with state.llm_limiter.slot(timeout_s=state.settings.llm_queue_timeout_s):
            result = await state.ollama.chat(messages)
    except (QueueFullError, QueueTimeoutError) as exc:
        raise HTTPException(status_code=429, detail="LLM is busy, retry shortly") from exc
    except OllamaUnavailableError as exc:
        raise HTTPException(
            status_code=503, detail="Ollama is not reachable. Is the Ollama app running?"
        ) from exc
    except OllamaResponseError as exc:
        logger.warning("Chat Ollama error: %s", exc)
        raise HTTPException(status_code=502, detail="Ollama returned an upstream error") from exc

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    logger.info(
        "chat ok model=%s messages=%d completion_tokens=%s tps=%s ms=%s",
        result.model,
        len(messages),
        result.completion_tokens,
        result.tokens_per_second,
        elapsed_ms,
    )
    return ChatResponse(
        reply=result.content,
        model=result.model,
        usage=ChatUsage(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            tokens_per_second=result.tokens_per_second,
            llm_duration_ms=result.total_duration_ms,
            request_duration_ms=elapsed_ms,
        ),
    )
