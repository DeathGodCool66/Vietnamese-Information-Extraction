"""Field-guided retrieval with configurable unit, scoring, and selection strategies."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
import re
from typing import Protocol

import numpy as np
from pyvi import ViTokenizer
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer, util

from src.contract.models import (
    CandidateEvidence,
    DocumentRepresentation,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)
from src.modules.m2_semantic_retriever.block_aggregator import aggregate_lines_to_units

ScoreFunction = Callable[[FieldSpec, RetrievalUnit], float]
UnitBuilder = Callable[[DocumentRepresentation], Sequence[RetrievalUnit]]
ScorerFactory = Callable[
    [DocumentRepresentation, Sequence[FieldSpec], Sequence[RetrievalUnit]],
    ScoreFunction,
]


class TopKFunction(Protocol):
    def __call__(
        self,
        field: FieldSpec,
        units: Sequence[RetrievalUnit],
        *,
        document: DocumentRepresentation,
        score_fn: ScoreFunction,
        top_k: int,
        min_score: float | None,
    ) -> list[tuple[int, float]]:
        ...


MODEL_NAME = "bkai-foundation-models/vietnamese-bi-encoder"
DEFAULT_MIN_SCORE = 0.20
_MODEL_INSTANCE: SentenceTransformer | None = None

VIETNAMESE_STOPWORDS = {
    "là", "của", "và", "các", "những", "này", "đó", "được", "trong", "tại",
    "với", "cho", "về", "theo", "từ", "đến", "hay", "hoặc", "nếu", "thì",
    "một", "có", "không", "như", "ví_dụ", "bao_gồm", "gồm", "nằm", "ở",
}

NEGATIVE_CLAUSE_PATTERN = re.compile(
    r"(?:,\s*|\s+)(?:không\s+phải|không\s+bao\s+gồm|không\s+gồm|trừ\s+trường\s+hợp|không\s+tính)\b.*$",
    flags=re.IGNORECASE,
)

SIGNATORY_PATTERNS = re.compile(
    r"(\bTM\.|\bKT\.|\bTL\.|\bTUQ\.|\bQ\.|CHỦ\s+TỊCH|THỦ\s+TƯỚNG|BỘ\s+TRƯỞNG|THỨ\s+TRƯỞNG|TRƯỞNG\s+BAN|GIÁM\s+ĐỐC|CHÁNH\s+VĂN\s+PHÒNG|CỤC\s+TRƯỞNG|VỤ\s+TRƯỞNG)",
    flags=re.IGNORECASE,
)

REFERENCED_DOC_PATTERN = re.compile(
    r"(?:\bsố\s*:?\s*\d+/\d{2,4}/|\b\d+/\d{4}/[A-ZĐÀ-Ỹ0-9-]+|\b\d+/[A-ZĐÀ-Ỹ]{2,}(?:-[A-ZĐÀ-Ỹ0-9]+)+|(?:luật|nghị\s+định|thông\s+tư|quyết\s+định|nghị\s+quyết|chỉ\s+thị|công\s+văn|thông\s+báo|kế\s+hoạch|tờ\s+trình)\s+[^;\.\n]{0,80}\bsố\s*:?\s*\d+)",
    flags=re.IGNORECASE,
)

ARTICLE_HEADER_PATTERN = re.compile(r"(?m)^\s*(?:Điều|ĐIỀU)\s+\d+[\.\:\s]")
APPENDIX_BOUNDARY_PATTERN = re.compile(
    r"(?m)^\s*(?:QUY\s+CHẾ|QUY\s+ĐỊNH|PHỤ\s+LỤC|DANH\s+MỤC)\b"
)


@dataclass
class _LocatedUnit:
    index: int
    unit: RetrievalUnit
    page: int
    bbox: list[float]  # [x0, y0, x1, y1] in [0.0, 1.0]


def get_bi_encoder() -> SentenceTransformer:
    global _MODEL_INSTANCE
    if _MODEL_INSTANCE is None:
        print(f"[M2] Loading embedding model '{MODEL_NAME}'...")
        _MODEL_INSTANCE = SentenceTransformer(MODEL_NAME)
    return _MODEL_INSTANCE


def segment_vietnamese_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", text).strip()
    return ViTokenizer.tokenize(cleaned) if cleaned else ""


def tokenize_for_bm25(text: str, *, strip_negative: bool = False) -> list[str]:
    working = NEGATIVE_CLAUSE_PATTERN.sub("", text.strip()) if strip_negative else text.strip()
    segmented = segment_vietnamese_text(working).lower()
    raw_tokens = re.findall(
        r"[a-z0-9àáảãạăắằẳẵặâấầẩẫậđèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵ_]+",
        segmented,
    )
    return [tok for tok in raw_tokens if len(tok) > 1 and tok not in VIETNAMESE_STOPWORDS]


########################################
#     Create retrieval units           #
########################################


def build_retrieval_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Build an ordered list of semantic units that reference their M1 source lines."""
    return aggregate_lines_to_units(document)


def build_line_units(document: DocumentRepresentation) -> list[RetrievalUnit]:
    """Build one unit per source line, in page and reading order."""
    ordered_lines = sorted(document.lines.values(), key=lambda line: (line.page, line.reading_order))
    return [
        RetrievalUnit(
            id=f"ru_{line.id}", text=line.text, line_ids=[line.id], reading_order=order
        )
        for order, line in enumerate(ordered_lines, start=1)
    ]


def _locate_units(
    document: DocumentRepresentation, units: Sequence[RetrievalUnit]
) -> list[_LocatedUnit]:
    enriched: list[_LocatedUnit] = []
    for idx, unit in enumerate(units):
        matched_lines = [document.lines[lid] for lid in unit.line_ids if lid in document.lines]
        if matched_lines:
            page_num = matched_lines[0].page
            union_bbox = [
                round(min(ln.bbox[0] for ln in matched_lines), 4),
                round(min(ln.bbox[1] for ln in matched_lines), 4),
                round(max(ln.bbox[2] for ln in matched_lines), 4),
                round(max(ln.bbox[3] for ln in matched_lines), 4),
            ]
        else:
            page_num = 1
            union_bbox = [0.0, 0.0, 1.0, 1.0]

        enriched.append(
            _LocatedUnit(
                index=idx,
                unit=unit,
                page=page_num,
                bbox=union_bbox,
            )
        )
    return enriched


########################################
#     Scoring & Prior functions        #
########################################


def _is_article_count_field(field: FieldSpec) -> bool:
    q_text = f"{field.id} {field.name}".lower()
    return field.id == "article_count" or any(
        kw in q_text for kw in ("article_count", "số lượng điều", "số điều")
    )


def _is_signer_field(field: FieldSpec) -> bool:
    q_text = f"{field.id} {field.name} {field.description}".lower()
    return any(kw in q_text for kw in ("signer", "signatory", "người ký", "chức vụ"))


def _compute_spatial_and_pattern_prior(
    field: FieldSpec,
    enriched: _LocatedUnit,
    total_pages: int,
) -> float:
    """Tính điểm thưởng/phạt dựa trên tọa độ 2D [0, 1], số trang và thể thức Nghị định 30."""
    q_text = f"{field.id} {field.name} {field.description}".lower()
    u_text = enriched.unit.text.strip()
    u_lower = u_text.lower()
    x_min, y_min, x_max, _ = enriched.bbox
    center_x = (x_min + x_max) / 2.0

    is_recipient_block = bool(re.match(r"^nơi\s+nhận\s*:", u_lower))
    wants_recipient = any(kw in q_text for kw in ("recipients", "nơi nhận", "kính gửi"))

    # 1. Chặn khối "Nơi nhận" cướp sóng các trường khác
    if is_recipient_block and not wants_recipient:
        return -0.35
    if wants_recipient:
        return 0.55 if is_recipient_block else -0.10

    # 2. Văn bản dẫn chiếu đầu tiên (kiểm tra TRƯỚC document_number để không đụng chuỗi con!)
    if any(kw in q_text for kw in ("referenced", "dẫn chiếu", "trích dẫn", "văn bản được nhắc")):
        # Tránh nhận nhầm số hiệu của chính văn bản ở góc Header Trái trang 1
        if enriched.page == 1 and y_min <= 0.16 and center_x < 0.50:
            return -0.30
        if REFERENCED_DOC_PATTERN.search(u_text):
            early_bonus = 0.12 if enriched.page == 1 else (0.06 if enriched.page == 2 else 0.0)
            return 0.48 + early_bonus
        if enriched.page == 1 and re.match(r"^(căn\s+cứ|về\s+việc|v/v)\b", u_lower):
            return 0.15
        return -0.05

    # 3. Nhóm Header Trái (Ô số 2 & 3: Cơ quan ban hành, Số ký hiệu)
    if any(kw in q_text for kw in ("issuing_agency", "cơ quan ban hành", "document_number", "số và ký hiệu", "số hiệu")):
        if enriched.page == 1 and y_min <= 0.24 and center_x < 0.50:
            if ("số" in q_text or "number" in q_text) and re.search(r"\bsố\s*:", u_lower):
                return 0.55
            return 0.45
        return -0.10

    # 4. Nhóm Header Phải (Ô số 4: Địa danh & Ngày ban hành)
    if any(kw in q_text for kw in ("issue_location", "địa danh", "issue_date", "ngày ban hành")):
        if enriched.page == 1 and y_min <= 0.25 and x_min >= 0.38 and center_x >= 0.52:
            if re.search(r"ngày\s+\d{0,2}\s*tháng\s+\d{0,2}\s*năm\s+\d{4}", u_lower):
                return 0.65
            return 0.40
        return -0.10

    # 5. Nhóm Tiêu đề & Trích yếu (Ô số 5a & 5b)
    if any(kw in q_text for kw in ("document_type", "tên loại văn bản", "document_title", "trích yếu")):
        first_line = u_text.split("\n")[0].strip()
        if enriched.page == 1 and 0.12 <= y_min <= 0.34 and first_line in (
            "QUYẾT ĐỊNH", "NGHỊ QUYẾT", "CHỈ THỊ", "THÔNG BÁO", "KẾ HOẠCH", "CÔNG VĂN",
        ):
            return 0.55
        return -0.05

    # 6. Nhóm Căn cứ ban hành
    if any(kw in q_text for kw in ("legal_bases", "căn cứ ban hành", "căn cứ pháp lý")):
        if re.match(r"^(căn\s+cứ|theo\s+đề\s+nghị|xét\s+đề\s+nghị)\b", u_lower):
            return 0.50
        return -0.05

    # 7. Nhóm Chữ ký & Người ký (hỗ trợ cả văn bản có Quy chế/Phụ lục đính kèm sau chữ ký)
    if _is_signer_field(field):
        if x_min >= 0.38 and center_x >= 0.52 and SIGNATORY_PATTERNS.search(u_text):
            return 0.65 if enriched.page == total_pages else 0.50
        return -0.10

    # 8. Nhóm Nội dung Điều 1 & Hiệu lực thi hành
    if any(kw in q_text for kw in ("decision_content", "điều 1", "phạm vi điều chỉnh")):
        if re.match(r"^(điều\s+1\b|1\.\s+phạm\s+vi)", u_lower):
            return 0.30
    if any(kw in q_text for kw in ("effective_date", "hiệu lực thi hành")):
        if "hiệu lực" in u_lower:
            return 0.35

    return 0.0


def _is_short_structural_heading(text: str) -> bool:
    stripped = text.strip()
    if len(stripped.split()) > 25:
        return False
    return bool(re.match(r"^(Điều|ĐIỀU|Chương|CHƯƠNG|Mục|MỤC)\s+([IVXLCDM]+|\d+)\b", stripped))


def _starts_new_major_article(text: str) -> bool:
    stripped = text.strip()
    if re.match(r"^(Điều|ĐIỀU|Chương|CHƯƠNG)\s+([IVXLCDM]+|\d+)\b", stripped):
        return True
    if re.match(r"^Nơi\s+nhận\s*:", stripped, flags=re.IGNORECASE):
        return True
    if SIGNATORY_PATTERNS.search(stripped) and len(stripped.split()) <= 25:
        return True
    return False


def _propagate_anchor_scores(
    field: FieldSpec,
    enriched_units: list[_LocatedUnit],
    base_scores: list[float],
) -> list[float]:
    """Lan tỏa điểm từ Tiêu đề Điều xuống Khoản con và từ Chức vụ ký xuống Tên người ký."""
    final_scores = list(base_scores)
    n = len(enriched_units)
    if n <= 1:
        return final_scores

    max_score = max(base_scores)
    wants_signer = _is_signer_field(field)

    for i, item in enumerate(enriched_units):
        # 1. Lan tỏa từ Tiêu đề Điều/Chương ngắn xuống các khoản con
        if _is_short_structural_heading(item.unit.text) and base_scores[i] >= max_score * 0.80:
            parent_score = base_scores[i]
            decay = 0.92
            for j in range(i + 1, min(i + 8, n)):
                if _starts_new_major_article(enriched_units[j].unit.text):
                    break
                propagated = parent_score * decay
                if propagated > final_scores[j]:
                    final_scores[j] = propagated
                decay = max(0.80, decay - 0.02)

        # 2. Nếu chức vụ và họ tên người ký bị tách thành 2 khối riêng do dấu đỏ quá lớn
        if wants_signer and base_scores[i] >= max_score * 0.75:
            x_min, _, x_max, _ = item.bbox
            if x_min >= 0.38 and ((x_min + x_max) / 2.0) >= 0.52 and SIGNATORY_PATTERNS.search(item.unit.text):
                for j in range(i + 1, min(i + 3, n)):
                    nxt = enriched_units[j]
                    if nxt.page != item.page:
                        break
                    nxt_center_x = (nxt.bbox[0] + nxt.bbox[2]) / 2.0
                    if nxt.bbox[0] >= 0.40 and nxt_center_x >= 0.52 and len(nxt.unit.text.split()) <= 8:
                        final_scores[j] = max(final_scores[j], base_scores[i] * 0.95)

    return final_scores


def _select_article_count_candidates(
    enriched_units: list[_LocatedUnit],
) -> list[tuple[int, float]]:
    """Lấy toàn bộ các khối đầu mục Điều <số> (không giới hạn top_k) + mốc ranh giới phụ lục."""
    article_indices = [
        item.index
        for item in enriched_units
        if ARTICLE_HEADER_PATTERN.search(item.unit.text)
    ]
    if not article_indices:
        return []

    first_art, last_art = article_indices[0], article_indices[-1]
    selected: dict[int, float] = {idx: 1.0 for idx in article_indices}

    # Bổ sung khối mốc ranh giới (Chữ ký / Quy chế / Phụ lục) nằm xen giữa để M3 không đếm nhầm phụ lục
    for item in enriched_units:
        if item.index in selected or not (first_art < item.index < last_art):
            continue
        text = item.unit.text.strip()
        center_x = (item.bbox[0] + item.bbox[2]) / 2.0
        is_appendix_mark = bool(APPENDIX_BOUNDARY_PATTERN.search(text))
        is_sig_mark = (
            item.bbox[0] >= 0.38
            and center_x >= 0.52
            and bool(SIGNATORY_PATTERNS.search(text))
        )
        if is_appendix_mark or is_sig_mark:
            selected[item.index] = 0.9

    return [(idx, selected[idx]) for idx in sorted(selected)]


def make_cosine_scorer(
    _document: DocumentRepresentation,
    fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
) -> ScoreFunction:
    """Prepare a cosine scorer that encodes and compares the inputs once per run."""
    field_indices = {field.id: index for index, field in enumerate(fields)}
    unit_indices = {unit.id: index for index, unit in enumerate(units)}

    @cache
    def cosine_matrix():
        model = get_bi_encoder()
        unit_embeddings = model.encode(
            [segment_vietnamese_text(unit.text) for unit in units],
            convert_to_tensor=True,
            normalize_embeddings=True,
        )
        field_embeddings = model.encode(
            [segment_vietnamese_text(f"{field.name}: {field.description}") for field in fields],
            convert_to_tensor=True,
            normalize_embeddings=True,
        )
        return util.cos_sim(field_embeddings, unit_embeddings)

    @cache
    def scores_for_field(field_id: str) -> list[float]:
        return cosine_matrix()[field_indices[field_id]].tolist()

    def score(field: FieldSpec, unit: RetrievalUnit) -> float:
        return scores_for_field(field.id)[unit_indices[unit.id]]

    return score


def make_hybrid_scorer(
    document: DocumentRepresentation,
    fields: Sequence[FieldSpec],
    units: Sequence[RetrievalUnit],
) -> ScoreFunction:
    """Score a field against the document's units once, then look up each pair."""
    located_units = _locate_units(document, units)
    unit_indices = {item.unit.id: item.index for item in located_units}
    fields_by_id = {field.id: field for field in fields}
    dense_score = make_cosine_scorer(document, fields, units)
    bm25_corpus = [tokenize_for_bm25(unit.text) or ["_empty_"] for unit in units]
    bm25_index = BM25Okapi(bm25_corpus)

    @cache
    def scores_for_field(field_id: str) -> list[float]:
        field = fields_by_id[field_id]
        query = tokenize_for_bm25(f"{field.name} {field.description}", strip_negative=True)
        raw_scores = bm25_index.get_scores(query) if query else [0.0] * len(units)
        max_bm25 = float(max(raw_scores))
        base_scores: list[float] = []
        for item, raw_score in zip(located_units, raw_scores, strict=True):
            bm25 = float(raw_score) / max_bm25 if max_bm25 > 1e-6 else 0.0
            prior = _compute_spatial_and_pattern_prior(field, item, document.total_pages)
            combined = 0.65 * max(0.0, dense_score(field, item.unit)) + 0.35 * bm25 + prior
            base_scores.append(max(0.0, min(1.0, combined)))

        return _propagate_anchor_scores(field, located_units, base_scores)

    def score(field: FieldSpec, unit: RetrievalUnit) -> float:
        return scores_for_field(field.id)[unit_indices[unit.id]]

    return score


########################################
#     Select top-k units               #
########################################


def select_top_k(
    field: FieldSpec,
    units: Sequence[RetrievalUnit],
    *,
    score_fn: ScoreFunction,
    top_k: int,
    min_score: float | None = None,
    document: DocumentRepresentation | None = None,
) -> list[tuple[int, float]]:
    """Score and rank up to top_k units. With no threshold, keep any score."""
    if top_k < 1:
        raise ValueError("top_k must be a positive integer")

    scored: list[tuple[int, float]] = []
    for index, unit in enumerate(units):
        score = float(score_fn(field, unit))
        if min_score is None or score >= min_score:
            scored.append((index, score))

    scored.sort(key=lambda item: (-item[1], item[0]))
    return scored[:top_k]


def select_percentile_k(
    field: FieldSpec,
    units: Sequence[RetrievalUnit],
    *,
    score_fn: ScoreFunction,
    top_k: int,
    percentile: float,
    min_score: float | None = None,
    document: DocumentRepresentation | None = None,
) -> list[tuple[int, float]]:
    """Keep the units scoring at or above the field's percentile, including ties."""
    if not 0 <= percentile <= 100:
        raise ValueError("percentile must be between 0 and 100")
    if not units:
        return []

    ranked = select_top_k(field, units, score_fn=score_fn, top_k=len(units))
    threshold = float(np.percentile([score for _, score in ranked], percentile))
    if min_score is not None:
        threshold = max(threshold, min_score)
    return [(index, score) for index, score in ranked if score >= threshold]


def select_hybrid_top_k(
    field: FieldSpec,
    units: Sequence[RetrievalUnit],
    *,
    document: DocumentRepresentation,
    score_fn: ScoreFunction,
    top_k: int,
    min_score: float | None = None,
) -> list[tuple[int, float]]:
    """Apply the current threshold and preserve the article-count exception."""
    if _is_article_count_field(field):
        return _select_article_count_candidates(_locate_units(document, units))

    return select_top_k(
        field,
        units,
        score_fn=score_fn,
        top_k=top_k,
        min_score=DEFAULT_MIN_SCORE if min_score is None else min_score,
    )


########################################
#     Run M2 retrieval                 #
########################################


def retrieve_fields(
    document: DocumentRepresentation,
    schema: TargetSchema,
    *,
    top_k: int = 5,
    min_score: float | None = None,
    build_units: UnitBuilder = build_retrieval_units,
    make_scorer: ScorerFactory = make_hybrid_scorer,
    top_k_fn: TopKFunction = select_hybrid_top_k,
) -> RetrievalResult:
    """Build units and let the selected top-k function score and rank them."""
    if top_k < 1:
        raise ValueError("top_k must be a positive integer")

    units = build_units(document)
    unit_map = {unit.id: unit for unit in units}
    if len(unit_map) != len(units):
        raise ValueError("The unit builder produced duplicate IDs.")

    results = [FieldRetrieval(field_id=field.id, evidence=[]) for field in schema.fields]
    if units:
        score_fn = make_scorer(document, schema.fields, units)
        for field, result in zip(schema.fields, results, strict=True):
            candidates = top_k_fn(
                field,
                units,
                document=document,
                score_fn=score_fn,
                top_k=top_k,
                min_score=min_score,
            )
            result.evidence = [
                CandidateEvidence(unit_id=units[index].id, rank=rank, score=round(float(score), 4))
                for rank, (index, score) in enumerate(candidates, start=1)
            ]

    return RetrievalResult(
        document_id=document.document_id,
        schema_id=schema.schema_id,
        retrieval_units=unit_map,
        results=results,
    )


def retrieve_full_text(
    document: DocumentRepresentation,
    schema: TargetSchema,
    *,
    top_k: int = 5,
) -> RetrievalResult:
    """Provide the entire document to each field as one unscored candidate."""
    if top_k < 1:
        raise ValueError("top_k must be a positive integer")

    unit_id = "full_document"
    units: dict[str, RetrievalUnit] = {}
    if document.lines:
        lines = sorted(document.lines.values(), key=lambda line: (line.page, line.reading_order))
        units[unit_id] = RetrievalUnit(
            id=unit_id,
            text="\n".join(line.text for line in lines),
            line_ids=[line.id for line in lines],
            reading_order=1,
        )

    return RetrievalResult(
        document_id=document.document_id,
        schema_id=schema.schema_id,
        retrieval_units=units,
        results=[
            FieldRetrieval(
                field_id=field.id,
                evidence=[CandidateEvidence(unit_id=unit_id, rank=1, score=None)] if units else [],
            )
            for field in schema.fields
        ],
    )
