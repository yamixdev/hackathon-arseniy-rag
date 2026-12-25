"""OpenAI-compatible asynchronous transport and response decoding."""

from asyncio import sleep
from threading import Lock
from time import monotonic
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from app.application.errors import (
    LLMConfigError,
    LLMError,
    LLMInvalidResponse,
    LLMRateLimit,
    LLMTimeout,
    LLMUnavailable,
)
from app.application.models import Generation
from app.domain.evidence import EvidenceSet
from app.infrastructure.ai.prompts import build_messages


class Settings(Protocol):
    """Provider connection parameters supplied at startup."""

    llm_timeout_seconds: float
    llm_max_retries: int
    llm_model: str
    llm_base_url: str
    llm_api_key: SecretStr

    @property
    def llm_configured(self) -> bool:
        """Report whether all required provider settings are present."""
        ...


class ProviderResponse(BaseModel):
    """Strict provider payload before citation validation."""

    answer: str = Field(max_length=8000)
    used: list[int] = Field(max_length=8)
    confidence: Literal["high", "medium", "low"]
    missing: bool


class LLMClient:
    """Negotiate structured output and bound transient retries."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        """Bind provider settings and share JSON-mode negotiation across requests."""
        self.settings = settings
        self.client = client
        self.reachable: bool | None = None
        self._format_lock = Lock()
        self._json_mode = True

    async def generate(
        self,
        question: str,
        company: str | None,
        history: list[str],
        evidence: EvidenceSet,
        *,
        evaluation: bool = False,
    ) -> Generation:
        """Map selected evidence to the provider wire format."""
        messages = build_messages(
            question,
            company,
            history,
            [
                {
                    "id": number,
                    "document": fragment.doc_title,
                    "company": fragment.company,
                    "section": fragment.section,
                    "page": fragment.page,
                    "text": fragment.text,
                }
                for number, fragment in enumerate(evidence.fragments, 1)
            ],
        )
        if not self.settings.llm_configured:
            raise LLMConfigError
        retry_count = 0 if evaluation else self.settings.llm_max_retries
        timeout = min(self.settings.llm_timeout_seconds, 25.0)
        deadline = monotonic() + timeout if evaluation else None
        for attempt in range(retry_count + 1):
            try:
                generation = await self._request(messages, deadline)
            except LLMError as error:
                self.reachable = False
                if isinstance(error, (LLMConfigError, LLMInvalidResponse)):
                    raise
                if attempt == retry_count:
                    raise
                await sleep(0.3)
            else:
                self.reachable = True
                return generation
        raise AssertionError("At least one LLM attempt is required")

    async def _request(self, messages: list[dict[str, str]], deadline: float | None) -> Generation:
        """Negotiate provider output format and decode one strictly validated draft."""
        payload = {
            "model": self.settings.llm_model,
            "temperature": 0,
            "messages": messages,
        }
        try:
            with self._format_lock:
                json_mode = self._json_mode
            response = await self._post(payload, json_mode, deadline)
            if json_mode and response.status_code in {400, 422}:
                response = await self._post(payload, False, deadline)
                if response.is_success:
                    with self._format_lock:
                        self._json_mode = False
            if response.status_code in {401, 403}:
                raise LLMConfigError
            if response.status_code == 429:
                raise LLMRateLimit
            if not response.is_success:
                raise LLMUnavailable
            message = response.json()["choices"][0]["message"]["content"]
            return Generation(
                **ProviderResponse.model_validate_json(message, strict=True).model_dump()
            )
        except httpx.InvalidURL as error:
            raise LLMConfigError from error
        except httpx.TimeoutException as error:
            raise LLMTimeout from error
        except httpx.RequestError as error:
            raise LLMUnavailable from error
        except (ValidationError, ValueError, KeyError, TypeError, IndexError) as error:
            raise LLMInvalidResponse from error

    async def _post(self, payload: dict, json_mode: bool, deadline: float | None) -> httpx.Response:
        """Send one authenticated completion within the remaining evaluation deadline."""
        timeout = self.settings.llm_timeout_seconds if deadline is None else deadline - monotonic()
        if timeout <= 0:
            raise LLMTimeout
        if json_mode:
            payload = {**payload, "response_format": {"type": "json_object"}}
        return await self.client.post(
            self.settings.llm_base_url.rstrip("/") + "/chat/completions",
            headers={
                "Authorization": f"Bearer {self.settings.llm_api_key.get_secret_value().strip()}"
            },
            json=payload,
            timeout=timeout,
        )
