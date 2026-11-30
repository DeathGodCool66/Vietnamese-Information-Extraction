"""LLM extraction for M3."""

import json
import math
import re
from collections.abc import Callable

from src.contract.models import ExtractedField, ExtractionResult, RetrievalResult, TargetSchema

from .llm_client import call_llm_flash_lite
from .prompt_builder import build_extraction_prompt

CODE_FENCE_PATTERN = re.compile(r"^```(?:json)?\s*|\s*```$", flags=re.IGNORECASE)


def build_prompt(schema: TargetSchema, retrieval: RetrievalResult) -> str:
    """Build the extraction prompt from the schema and retrieved evidence."""
    return build_extraction_prompt(schema, retrieval)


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
        # Leave omitted keys absent so M4 can distinguish them from explicit nulls.
        if field.id not in payload:
            continue
        value = _normalize_scalar(payload[field.id], field.type)
        fields.append(ExtractedField(field_id=field.id, value=value))

    return fields


def extract_fields(
    schema: TargetSchema,
    retrieval: RetrievalResult,
    call_llm: Callable[[str], str] = call_llm_flash_lite,
) -> ExtractionResult:
    """Build the prompt, call the LLM, and package its normalized results."""
    prompt = build_prompt(schema, retrieval)
    response = call_llm(prompt)

    fields = normalize_response(response, schema)
    return ExtractionResult(
        document_id=retrieval.document_id,
        schema_id=schema.schema_id,
        fields=fields,
    )