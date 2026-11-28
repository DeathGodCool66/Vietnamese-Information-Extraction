"""LLM extraction for M3 (Gemini API with automatic model fallback)."""

import json
import math
import os
import re
import time

from dotenv import load_dotenv
from google import genai
from google.genai import types
from google.genai.errors import APIError

from src.contract.models import ExtractedField, ExtractionResult, RetrievalResult, TargetSchema
from src.modules.m3_llm_extractor.prompt_builder import (
    SYSTEM_INSTRUCTION,
    build_extraction_prompt,
)

load_dotenv()

DEFAULT_MODEL = "gemini-3.5-flash-lite"

FALLBACK_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-4-hydrogen",
]

CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.IGNORECASE)


def build_prompt(schema: TargetSchema, retrieval: RetrievalResult) -> str:
    """Build the extraction prompt from the schema and retrieved evidence."""
    return build_extraction_prompt(schema, retrieval)


def call_llm(
    prompt: str,
    *,
    model_name: str | None = None,
    fallback_models: list[str] | None = None,
    api_key: str | None = None,
    max_retries: int = 2,
    retry_wait_seconds: int = 10,
    timeout_seconds: int = 45,
) -> str:
    """Send the prompt to Gemini with automatic fallback and return its raw JSON text."""
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise EnvironmentError(
            "Thiếu GEMINI_API_KEY. Hãy tạo tệp .env chứa GEMINI_API_KEY=... ở thư mục gốc VNIEv2."
        )

    client = genai.Client(
        api_key=key,
        http_options=types.HttpOptions(timeout=timeout_seconds * 1000),
    )

    primary_model = model_name or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
    candidates = fallback_models if fallback_models is not None else FALLBACK_MODELS
    models_to_try = [primary_model] + [m for m in candidates if m != primary_model]

    last_error: Exception | None = None

    for current_model in models_to_try:
        for attempt in range(1, max_retries + 1):
            try:
                t0 = time.perf_counter()
                print(
                    f"[M3] Calling {current_model} (attempt {attempt}/{max_retries})...",
                    flush=True,
                )
                response = client.models.generate_content(
                    model=current_model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=SYSTEM_INSTRUCTION,
                        response_mime_type="application/json",
                        temperature=0.0,
                    ),
                )
                if not response.text or not response.text.strip():
                    raise ValueError("LLM returned empty response text.")

                print(
                    f"[M3] Success with {current_model} in {time.perf_counter() - t0:.2f}s",
                    flush=True,
                )
                return response.text.strip()
            except APIError as exc:
                last_error = exc
                if exc.code in (500, 503, 504):
                    if attempt < max_retries:
                        wait_time = 5 * attempt
                        print(f"[M3] {current_model} overloaded ({exc.code}). Waiting {wait_time}s...", flush=True)
                        time.sleep(wait_time)
                    else:
                        print(f"[M3] {current_model} still unavailable ({exc.code}). Trying next model...", flush=True)
                elif exc.code == 429:
                    if attempt < max_retries:
                        wait_time = retry_wait_seconds * attempt
                        print(f"[M3] {current_model} rate limited (429). Waiting {wait_time}s...", flush=True)
                        time.sleep(wait_time)
                    else:
                        print(f"[M3] {current_model} quota exhausted (429). Trying next model...", flush=True)
                elif exc.code == 404:
                    print(f"[M3] Skipping {current_model} (404 - model not available).", flush=True)
                    break
                else:
                    raise
            except Exception as exc:
                last_error = exc
                print(
                    f"[M3] Request error on {current_model}: {type(exc).__name__}. Trying next model...",
                    flush=True,
                )
                break

    if last_error is not None:
        raise last_error
    raise RuntimeError("M3: Failed to get a response from all configured LLM models.")


def _normalize_scalar(raw_value: object, field_type: str) -> str | int | float | None:
    """Normalize a flat JSON scalar value while preserving explicit nulls for M4."""
    if raw_value is None:
        return None
    if isinstance(raw_value, bool):
        raise ValueError(f"M3: Unexpected boolean value '{raw_value}' in LLM JSON output.")
    if isinstance(raw_value, (dict, list)):
        raise ValueError("M3: LLM response must be a flat JSON object without nested objects or arrays.")

    if field_type == "number":
        if isinstance(raw_value, int):
            return raw_value
        if isinstance(raw_value, float):
            if not math.isfinite(raw_value):
                return None
            return int(raw_value) if raw_value.is_integer() else raw_value
        if isinstance(raw_value, str):
            cleaned = raw_value.strip()
            if not cleaned:
                return None
            compact = cleaned.replace(" ", "")
            try:
                return int(compact)
            except ValueError:
                try:
                    num = float(compact.replace(",", "."))
                    if math.isfinite(num):
                        return int(num) if num.is_integer() else num
                except ValueError:
                    # Giữ nguyên chuỗi để M4 kiểm tra và báo lỗi kiểu dữ liệu
                    return cleaned
        return str(raw_value).strip() or None

    # field_type == "string"
    cleaned = str(raw_value).strip()
    return cleaned if cleaned else None


def normalize_response(response: str, schema: TargetSchema) -> list[ExtractedField]:
    """Validate the JSON response format and normalize the extracted fields."""
    cleaned_text = CODE_FENCE_PATTERN.sub("", response.strip()).strip()
    try:
        payload = json.loads(cleaned_text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"M3: LLM response is not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError(
            f"M3: Expected a flat JSON object keyed by field ID, got {type(payload).__name__}."
        )

    fields: list[ExtractedField] = []
    for field in schema.fields:
        raw_val = payload.get(field.id, None)
        value = _normalize_scalar(raw_val, field.type)
        fields.append(ExtractedField(field_id=field.id, value=value))

    return fields


def extract_fields(schema: TargetSchema, retrieval: RetrievalResult) -> ExtractionResult:
    """Build the prompt, call the LLM, and package its normalized results."""
    prompt = build_prompt(schema, retrieval)
    response = call_llm(prompt)

    fields = normalize_response(response, schema)
    return ExtractionResult(
        document_id=retrieval.document_id,
        schema_id=schema.schema_id,
        fields=fields,
    )