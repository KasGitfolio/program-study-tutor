"""Thin wrapper around the Anthropic SDK: streaming text, JSON (structured output) completions,
usage extraction, and friendly error mapping. Tests swap this out for a fake (see tests/fakes.py)."""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Iterator, Protocol

import anthropic

from .config import Settings

log = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Usage:
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    stop_reason: str | None = None
    extra: dict = field(default_factory=dict)


class LLM(Protocol):
    def stream(self, system: list[dict], messages: list[dict], max_tokens: int = 16000) -> Iterator[str | Usage]:
        """Yield text deltas, then a final Usage object."""

    def complete_json(self, system: list[dict], messages: list[dict], schema: dict,
                      max_tokens: int = 16000) -> tuple[dict, Usage]:
        ...


def _usage_from(msg) -> Usage:
    u = msg.usage
    return Usage(
        model=getattr(msg, "model", "") or "",
        input_tokens=getattr(u, "input_tokens", 0) or 0,
        output_tokens=getattr(u, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        stop_reason=msg.stop_reason,
    )


NOT_CONNECTED = "The AI isn't connected yet. Open Settings and add your Anthropic API key."


def _map_error(exc: Exception) -> LLMError:
    if isinstance(exc, anthropic.AuthenticationError):
        return LLMError("Anthropic rejected the saved API key. Open Settings to replace it.")
    if isinstance(exc, anthropic.PermissionDeniedError):
        return LLMError("This API key is not allowed to use the configured model.")
    if isinstance(exc, anthropic.NotFoundError):
        return LLMError("The configured model was not found. Check AITUTOR_MODEL.")
    if isinstance(exc, anthropic.RateLimitError):
        return LLMError("Rate limited by the API. Wait a moment and try again.", retryable=True)
    if isinstance(exc, anthropic.BadRequestError):
        return LLMError(f"The API rejected the request: {exc.message}")
    if isinstance(exc, anthropic.APITimeoutError):
        return LLMError("The API request timed out. Try again.", retryable=True)
    if isinstance(exc, anthropic.APIConnectionError):
        return LLMError("Could not reach the Anthropic API. Check your connection.", retryable=True)
    if isinstance(exc, anthropic.APIStatusError):
        return LLMError(f"API error ({exc.status_code}). Try again shortly.", retryable=exc.status_code >= 500)
    if isinstance(exc, TypeError) and ("api_key" in str(exc).lower() or "authentication" in str(exc).lower()):
        return LLMError(NOT_CONNECTED)
    return LLMError(f"Unexpected error talking to the API: {exc.__class__.__name__}")


@dataclass
class KeyCheck:
    ok: bool
    message: str           # safe to show; never contains the key
    retryable: bool = False


def check_key(key: str, model: str) -> KeyCheck:
    """Validate a key with a free Models API lookup of the configured model (no tokens are billed)."""
    client = anthropic.Anthropic(api_key=key, max_retries=1, timeout=anthropic.Timeout(20.0, connect=10.0))
    try:
        client.models.retrieve(model)
        return KeyCheck(True, "Connected.")
    except anthropic.AuthenticationError:
        return KeyCheck(False, "Anthropic didn't accept this key. Check that you copied the whole key "
                               "(it starts with “sk-ant-”) and that it hasn't been revoked.")
    except anthropic.PermissionDeniedError:
        return KeyCheck(False, f"This key works but isn't allowed to use the model {model}. Check the key's "
                               "workspace permissions in the Anthropic Console.")
    except anthropic.NotFoundError:
        return KeyCheck(False, f"This key works but the model {model} isn't available to it.")
    except anthropic.RateLimitError:
        return KeyCheck(False, "Anthropic is rate-limiting this key right now. Wait a minute and try again.", True)
    except (anthropic.APIConnectionError, anthropic.APITimeoutError):
        return KeyCheck(False, "Couldn't reach Anthropic to check the key. Check your internet connection.", True)
    except anthropic.APIStatusError as exc:
        return KeyCheck(False, f"Anthropic returned an error ({exc.status_code}) while checking the key. "
                               "Try again shortly.", exc.status_code >= 500)
    except Exception as exc:  # never echo the exception text: it could in theory contain request details
        log.warning("key check failed: %s", exc.__class__.__name__)
        return KeyCheck(False, "Something went wrong while checking the key. Try again.", True)
    finally:
        client.close()


class AnthropicLLM:
    def __init__(self, settings: Settings, credentials=None):
        self.settings = settings
        self.credentials = credentials
        self._client: anthropic.Anthropic | None = None
        self._client_version = -1
        self._lock = threading.Lock()

    @property
    def client(self) -> anthropic.Anthropic:
        """Client built from the current key; rebuilt automatically after the key is replaced or removed."""
        version = self.credentials.version if self.credentials else 0
        with self._lock:
            if self._client is None or self._client_version != version:
                key = self.credentials.get_key() if self.credentials else None
                kwargs = {"api_key": key} if key else {}  # no key: SDK falls back to an `ant auth login` profile
                old, self._client = self._client, anthropic.Anthropic(
                    max_retries=3, timeout=anthropic.Timeout(300.0, connect=10.0), **kwargs)
                self._client_version = version
                if old is not None:
                    old.close()
            return self._client

    def _common(self) -> dict:
        return {
            "model": self.settings.model,
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",  # server-side fallback if the model declines a request
        }

    def stream(self, system, messages, max_tokens=16000):
        try:
            with self.client.beta.messages.stream(
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_config={"effort": self.settings.effort},
                **self._common(),
            ) as stream:
                for text in stream.text_stream:
                    yield text
                final = stream.get_final_message()
        except LLMError:
            raise
        except Exception as exc:
            log.warning("LLM stream failed: %r", exc)
            raise _map_error(exc) from exc
        usage = _usage_from(final)
        if final.stop_reason == "refusal":
            yield "\n\n_The model declined to answer this request._"
        elif final.stop_reason == "max_tokens":
            yield "\n\n_(Answer cut off at the length limit.)_"
        yield usage

    def complete_json(self, system, messages, schema, max_tokens=16000):
        try:
            with self.client.beta.messages.stream(
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_config={"effort": self.settings.effort,
                               "format": {"type": "json_schema", "schema": schema}},
                **self._common(),
            ) as stream:
                final = stream.get_final_message()
        except Exception as exc:
            log.warning("LLM JSON call failed: %r", exc)
            raise _map_error(exc) from exc
        usage = _usage_from(final)
        if final.stop_reason == "refusal":
            raise LLMError("The model declined to generate this content.")
        if final.stop_reason == "max_tokens":
            raise LLMError("The generated output was too long and got cut off. Try a smaller lecture or fewer items.",
                           retryable=True)
        text = "".join(b.text for b in final.content if b.type == "text")
        try:
            return json.loads(text), usage
        except json.JSONDecodeError as exc:
            raise LLMError("The model returned malformed output. Try again.", retryable=True) from exc
