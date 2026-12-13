"""Gemini call strategies for M3."""

import os
import time
from collections.abc import Callable, Sequence
from contextvars import ContextVar

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError

from .prompt_builder import SYSTEM_INSTRUCTION

load_dotenv()

token_usage_observer: ContextVar[Callable[[int | None, int | None, bool], None] | None] = ContextVar(
    "token_usage_observer", default=None
)

FLASH_LITE_MODEL = "gemini-3.5-flash-lite"
FALLBACK_MODELS = (
    FLASH_LITE_MODEL,
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
)


def _generate_with_models(
    prompt: str,
    models: Sequence[str],
    *,
    api_key: str | None,
    max_retries: int,
    retry_wait_seconds: int,
    timeout_seconds: int,
    retry_request_errors: bool,
    on_prompt_tokens: Callable[[int | None], None] | None = None,
) -> str:
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise EnvironmentError(
            "Thiếu GEMINI_API_KEY. Hãy tạo tệp .env chứa GEMINI_API_KEY=... "
            "ở thư mục gốc VNIEv2."
        )
    if max_retries < 1:
        raise ValueError("M3: max_retries must allow at least one attempt.")

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        temperature=0.0,
    )
    last_error: Exception | None = None
    with genai.Client(
        api_key=key,
        http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
    ) as client:
        for model in models:
            for attempt in range(1, max_retries + 1):
                usage = None
                succeeded = False
                try:
                    started_at = time.perf_counter()
                    print(f"[M3] Calling {model} (attempt {attempt}/{max_retries})...", flush=True)
                    response = client.models.generate_content(
                        model=model,
                        contents=prompt,
                        config=config,
                    )
                    usage = getattr(response, "usage_metadata", None)
                    text = (response.text or "").strip()
                    if not text:
                        raise ValueError("LLM returned empty response text.")
                except APIError as exc:
                    last_error = exc
                    if exc.code == 404:
                        break
                    if exc.code not in (429, 500, 503, 504):
                        raise
                    wait_seconds = retry_wait_seconds if exc.code == 429 else 5
                except Exception as exc:
                    last_error = exc
                    if not retry_request_errors:
                        break
                    wait_seconds = retry_wait_seconds
                else:
                    succeeded = True
                    elapsed = time.perf_counter() - started_at
                    print(f"[M3] Success with {model} in {elapsed:.2f}s", flush=True)
                    if on_prompt_tokens is not None:
                        on_prompt_tokens(getattr(usage, "prompt_token_count", None))
                    return text
                finally:
                    if (observer := token_usage_observer.get()) is not None:
                        observer(
                            getattr(usage, "prompt_token_count", None),
                            getattr(usage, "total_token_count", None),
                            succeeded,
                        )

                if attempt < max_retries:
                    delay = wait_seconds * attempt
                    print(f"[M3] Retrying {model} in {delay}s...", flush=True)
                    time.sleep(delay)

    if last_error is not None:
        raise last_error
    raise RuntimeError("M3: Failed to get a response from the configured LLM models.")


def call_llm_with_fallback(
    prompt: str,
    *,
    model_name: str | None = None,
    fallback_models: Sequence[str] | None = None,
    api_key: str | None = None,
    max_retries: int = 2,
    retry_wait_seconds: int = 10,
    timeout_seconds: int = 45,
) -> str:
    """Try the primary model and switch to fallbacks if it cannot respond."""
    primary = model_name or os.getenv("GEMINI_MODEL", FLASH_LITE_MODEL)
    candidates = FALLBACK_MODELS if fallback_models is None else fallback_models
    models = [primary, *(model for model in candidates if model != primary)]
    return _generate_with_models(
        prompt,
        models,
        api_key=api_key,
        max_retries=max_retries,
        retry_wait_seconds=retry_wait_seconds,
        timeout_seconds=timeout_seconds,
        retry_request_errors=False,
    )


def call_llm_flash_lite(
    prompt: str,
    *,
    api_key: str | None = None,
    max_retries: int = 2,
    retry_wait_seconds: int = 10,
    timeout_seconds: int = 45,
    on_prompt_tokens: Callable[[int | None], None] | None = None,
) -> str:
    """Retry Gemini 3.5 Flash-Lite only. The attempt limit includes the first call."""
    return _generate_with_models(
        prompt,
        (FLASH_LITE_MODEL,),
        api_key=api_key,
        max_retries=max_retries,
        retry_wait_seconds=retry_wait_seconds,
        timeout_seconds=timeout_seconds,
        retry_request_errors=True,
        on_prompt_tokens=on_prompt_tokens,
    )
