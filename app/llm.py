"""Talks to any OpenAI-compatible AI service, and never trusts the shape of the answer.

Changing the provider (Groq now, a private model in a customer's cloud later) means
changing LLM_BASE_URL, LLM_MODEL and LLM_API_KEY in .env, not this code.
"""

import json
import time
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import settings

T = TypeVar("T", bound=BaseModel)
RETRYABLE = {408, 429, 500, 502, 503, 504}
MAX_WAIT_SECONDS = 65  # a longer wait means a daily limit: stop and say so


def _describe(response: httpx.Response) -> str:
    """A short reason. The raw error can hold account details, and this text ends up in reports."""
    known = {401: "the API key was rejected", 404: "the model was not found", 413: "the request was too large",
             429: "the AI service's usage limit was reached"}
    return f"{known.get(response.status_code, 'the AI service returned an error')} (HTTP {response.status_code})"


class LLMError(Exception):
    """The AI could not be reached, or never gave a usable answer."""


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0


class LLM:
    def __init__(self, transport: httpx.BaseTransport | None = None, max_retries: int = 5):
        self.usage = Usage()
        self.max_retries = max_retries
        key = settings.llm_api_key.get_secret_value().strip()
        self._http = httpx.Client(
            base_url=settings.llm_base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {key}"},
            timeout=90, transport=transport,
        )

    def ask(self, system: str, user: str, answer: type[T], context: dict[str, Any] | None = None) -> T:
        """Ask for JSON, validate it, and give the AI one chance to correct a bad answer."""
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in range(2):
            content = self._chat(messages)
            try:
                return answer.model_validate(json.loads(content), context=context)
            except (json.JSONDecodeError, ValidationError) as exc:
                if isinstance(exc, ValidationError):  # short and readable, it may end up in a report
                    error = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'answer'}: {e['msg']}" for e in exc.errors()[:3])
                else:
                    error = f"not valid JSON ({exc})"
                messages += [
                    {"role": "assistant", "content": content},
                    {"role": "user", "content": f"That answer was invalid: {error}\nReply with corrected JSON only."},
                ]
        raise LLMError(f"invalid answer twice: {error}")

    def _chat(self, messages: list[dict]) -> str:
        body: dict[str, Any] = {
            "model": settings.llm_model, "messages": messages, "temperature": 0,
            "max_tokens": 2500, "response_format": {"type": "json_object"},
        }
        if settings.llm_reasoning_effort:
            body["reasoning_effort"] = settings.llm_reasoning_effort
        start = time.perf_counter()
        response = self._post(body)
        try:
            data = response.json()
            content = data["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("unexpected response from the AI service") from exc
        used = data.get("usage") or {}
        self.usage.calls += 1
        self.usage.input_tokens += used.get("prompt_tokens", 0)
        self.usage.output_tokens += used.get("completion_tokens", 0)
        self.usage.seconds += time.perf_counter() - start  # includes waiting for rate limits
        return content

    def _post(self, body: dict) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            wait = 2.0**attempt
            try:
                response = self._http.post("/chat/completions", json=body)
            except httpx.TransportError as exc:
                problem = f"network problem: {type(exc).__name__}"
            else:
                if response.status_code < 400:
                    return response
                problem = _describe(response)
                bad_json = response.status_code == 400 and "json_validate_failed" in response.text
                if response.status_code not in RETRYABLE and not bad_json:
                    raise LLMError(problem)
                try:
                    wait = max(wait, float(response.headers.get("retry-after", 0)))
                except ValueError:
                    pass
            if attempt == self.max_retries or wait > MAX_WAIT_SECONDS:
                break
            time.sleep(wait)
        raise LLMError(problem)
