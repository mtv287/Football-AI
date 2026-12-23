"""Football chatbot endpoint backed by the local Ollama model."""

from __future__ import annotations

import logging
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator, model_validator

from app.config import MAX_CHAT_CHARS, MAX_CHAT_MESSAGES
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


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=MAX_CHAT_MESSAGES)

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
    source: Literal["llm_generated"] = "llm_generated"
    usage: ChatUsage


def _check_limits(req: ChatRequest, request: Request) -> None:
    settings = request.app.state.settings
    errors = []
    if len(req.messages) > settings.chat_max_messages:
        errors.append(f"at most {settings.chat_max_messages} messages allowed")
    if any(len(m.content) > settings.chat_max_chars for m in req.messages):
        errors.append(f"each message must be at most {settings.chat_max_chars} characters")
    if sum(len(m.content) for m in req.messages) > settings.chat_max_total_chars:
        errors.append(f"total content must be at most {settings.chat_max_total_chars} characters")
    if errors:
        raise HTTPException(status_code=422, detail=errors)


def _build_messages(req: ChatRequest, system_prompt: str) -> list[dict[str, str]]:
    messages = [m.model_dump() for m in req.messages]
    if system_prompt:
        return [{"role": "system", "content": system_prompt}, *messages]
    return messages


@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, request: Request) -> ChatResponse:
    _check_limits(req, request)
    state = request.app.state
    messages = _build_messages(req, state.settings.chat_system_prompt)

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
        raise HTTPException(status_code=502, detail=f"Ollama error: {exc}") from exc

    elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
    logger.info(
        "chat ok model=%s messages=%d completion_tokens=%s tps=%s ms=%s",
        result.model, len(messages), result.completion_tokens, result.tokens_per_second,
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
