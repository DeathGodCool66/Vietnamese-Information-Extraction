"""LLM extraction for M3."""

from src.contract.models import ExtractedField, ExtractionResult, RetrievalResult, TargetSchema


def build_prompt(schema: TargetSchema, retrieval: RetrievalResult) -> str:
    """Build the extraction prompt from the schema and retrieved evidence."""
    # TODO: Include each field's name, description, and candidate unit text.
    # TODO: Request a flat JSON object keyed by field ID.
    raise NotImplementedError("M3: prompt creation is not implemented yet.")


def call_llm(prompt: str) -> str:
    """Send the prompt to the LLM and return its raw response text."""
    # TODO: Call the configured LLM and extract the response text.
    raise NotImplementedError("M3: LLM invocation is not implemented yet.")


def normalize_response(response: str, schema: TargetSchema) -> list[ExtractedField]:
    """Validate the JSON response format and normalize the extracted fields."""
    # TODO: Parse the response as JSON and report a format error if parsing fails.
    # TODO: Require a flat JSON object before mapping its keys to schema field IDs.
    # TODO: Preserve explicit null values and leave field validation to M4.
    raise NotImplementedError("M3: response normalization is not implemented yet.")


def extract_fields(schema: TargetSchema, retrieval: RetrievalResult) -> ExtractionResult:
    """Build the prompt, call the LLM, and package its normalized results."""
    # Build one prompt using the schema and each field's retrieved context.
    prompt = build_prompt(schema, retrieval)
    response = call_llm(prompt)

    # Check the JSON format and package the extracted fields for M4.
    fields = normalize_response(response, schema)
    return ExtractionResult(
        document_id=retrieval.document_id,
        schema_id=schema.schema_id,
        fields=fields,
    )
