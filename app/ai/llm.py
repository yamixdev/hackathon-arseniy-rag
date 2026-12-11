from threading import Lock
from time import sleep
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings


class LLMError(Exception):
    pass


class LLMConfigError(LLMError):
    pass


class LLMTimeout(LLMError):
    pass


class LLMRateLimit(LLMError):
    pass


class LLMUnavailable(LLMError):
    pass


class LLMInvalidResponse(LLMError):
    pass


class Generation(BaseModel):
    answer: str = Field(max_length=8000)
    used: list[int] = Field(max_length=8)
    confidence: Literal["high", "medium", "low"]
    missing: bool


class LLMClient:
    def __init__(self, settings: Settings, client: httpx.Client) -> None:
        self.settings = settings
        self.client = client
        self.reachable: bool | None = None
        self._format_lock = Lock()
        self._json_mode = True

    def generate(self, messages: list[dict[str, str]]) -> Generation:
        if not self.settings.llm_configured:
            raise LLMConfigError
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                generation = self._request(messages)
            except LLMError as error:
                self.reachable = False
                if isinstance(error, (LLMConfigError, LLMInvalidResponse)):
                    raise
                if attempt == self.settings.llm_max_retries:
                    raise
                sleep(0.3)
            else:
                self.reachable = True
                return generation
        raise AssertionError("At least one LLM attempt is required")

    def _request(self, messages: list[dict[str, str]]) -> Generation:
        payload = {
            "model": self.settings.llm_model,
            "temperature": 0,
            "messages": messages,
        }
        try:
            with self._format_lock:
                json_mode = self._json_mode
            response = self._post(payload, json_mode)
            if json_mode and response.status_code in {400, 422}:
                # Some OpenAI-compatible providers only support plain chat completions.
                response = self._post(payload, False)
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
            return Generation.model_validate_json(message, strict=True)
        except httpx.InvalidURL as error:
            raise LLMConfigError from error
        except httpx.TimeoutException as error:
            raise LLMTimeout from error
        except httpx.RequestError as error:
            raise LLMUnavailable from error
        except (ValidationError, ValueError, KeyError, TypeError, IndexError) as error:
            raise LLMInvalidResponse from error

    def _post(self, payload: dict, json_mode: bool) -> httpx.Response:
        if json_mode:
            payload = {**payload, "response_format": {"type": "json_object"}}
        return self.client.post(
            self.settings.llm_base_url.rstrip("/") + "/chat/completions",
            headers={
                "Authorization": f"Bearer {self.settings.llm_api_key.get_secret_value().strip()}"
            },
            json=payload,
        )
