"""Two-stage layout-aware M2 retriever: Block Aggregator + Qwen3-Reranker-0.6B + Weighted RRF."""

from collections.abc import Sequence
import re

import numpy as np
from rank_bm25 import BM25Okapi

from src.contract.models import (
    CandidateEvidence,
    DocumentRepresentation,
    FieldRetrieval,
    FieldSpec,
    RetrievalResult,
    RetrievalUnit,
    TargetSchema,
)
from src.modules.m2_semantic_retriever.reranker import format_layout_header, get_reranker
from src.modules.m2_semantic_retriever.retriever import (
    build_retrieval_units,
    get_bi_encoder,
    segment_vietnamese_text,
    tokenize_for_bm25,
)

STAGE1_COSINE_WEIGHT = 0.65
STAGE1_BM25_WEIGHT = 0.35
STAGE1_TOP_M = 35
BOUNDARY_HEAD_BLOCKS = 4
BOUNDARY_TAIL_BLOCKS = 3

MAXP_MAX_WORDS = 120
MAXP_WINDOW_WORDS = 100
MAXP_STRIDE_WORDS = 60

RRF_K = 10
RRF_STAGE2_WEIGHT = 0.70
RRF_STAGE1_WEIGHT = 0.30

_ARTICLE_HEADING_RE = re.compile(
    r"^(?:Điều|ĐIỀU|Article)\s+\d+(?:\s*[\.\:\-–]|\s|$)"
)
_BOUNDARY_MARKER_RE = re.compile(
    r"(?:^|\n)\s*(?:"
    r"PHỤ\s+LỤC|Phụ\s+lục|Kèm\s+theo\s+(?:Quyết\s+định|Thông\s+tư|Nghị\s+định|Công\s+văn)|"
    r"Nơi\s+nhận\s*:|"
    r"(?:TM\.|KT\.|TL\.|TUQ\.)\s*[A-ZÀ-ỸĐ]|"
    r"(?:CHỦ\s+TỊCH|PHÓ\s+CHỦ\s+TỊCH|THỦ\s+TƯỚNG|PHÓ\s+THỦ\s+TƯỚNG|"
    r"BỘ\s+TRƯỞNG|THỨ\s+TRƯỞNG|CHỦ\s+NHIỆM|GIÁM\s+ĐỐC)\b"
    r")",
    flags=re.IGNORECASE,
)


def _is_article_count_field(field: FieldSpec) -> bool:
    fid = field.id.lower()
    desc = f"{field.name} {field.description}".lower()
    if "article_count" in fid or "so_dieu" in fid:
        return True
    return field.type == "number" and ("số điều" in desc or "số lượng điều" in desc)


def _unit_page_and_bbox(
    document: DocumentRepresentation, unit: RetrievalUnit
) -> tuple[int, list[float]]:
    lines = [document.lines[lid] for lid in unit.line_ids if lid in document.lines]
    if not lines:
        return 1, [0.0, 0.0, 1.0, 1.0]
    page = min(ln.page for ln in lines)
    bbox = [
        min(ln.bbox[0] for ln in lines),
        min(ln.bbox[1] for ln in lines),
        max(ln.bbox[2] for ln in lines),
        max(ln.bbox[3] for ln in lines),
    ]
    return page, bbox


def _select_article_count_evidence(units: Sequence[RetrievalUnit]) -> list[CandidateEvidence]:
    """Giữ toàn bộ khối tiêu đề Điều cùng các mốc ranh giới chữ ký/phụ lục (giống Hybrid)."""
    article_indices = [
        i for i, u in enumerate(units) if _ARTICLE_HEADING_RE.match(u.text.strip())
    ]
    if not article_indices:
        return []

    first_art = article_indices[0]
    last_art = article_indices[-1]
    selected: list[int] = list(article_indices)

    for i, u in enumerate(units):
        if i in selected:
            continue
        if first_art < i <= last_art + 3 and _BOUNDARY_MARKER_RE.search(u.text):
            selected.append(i)

    selected.sort()
    return [
        CandidateEvidence(unit_id=units[idx].id, rank=rank, score=1.0)
        for rank, idx in enumerate(selected, start=1)
    ]


def _stage1_scores(
    field: FieldSpec,
    unit_embeddings: np.ndarray,
    bm25: BM25Okapi | None,
) -> list[float]:
    n_units = int(unit_embeddings.shape[0])
    if n_units == 0:
        return []

    query_raw = f"{field.name}: {field.description}"
    encoder = get_bi_encoder()
    q_emb = encoder.encode(
        [segment_vietnamese_text(query_raw)],
        normalize_embeddings=True,
        show_progress_bar=False,
    )[0]
    cos_vals = np.dot(unit_embeddings, q_emb)

    if bm25 is not None:
        q_tokens = tokenize_for_bm25(query_raw, strip_negative=True)
        raw_bm25 = bm25.get_scores(q_tokens) if q_tokens else np.zeros(n_units, dtype=float)
        max_bm25 = float(np.max(raw_bm25)) if n_units > 0 else 0.0
    else:
        raw_bm25 = np.zeros(n_units, dtype=float)
        max_bm25 = 0.0

    scores: list[float] = []
    for i in range(n_units):
        c = max(0.0, float(cos_vals[i]))
        b = (float(raw_bm25[i]) / max_bm25) if max_bm25 > 0.0 else 0.0
        scores.append(STAGE1_COSINE_WEIGHT * c + STAGE1_BM25_WEIGHT * b)
    return scores


def retrieve_block_qwen_rrf(
    document: DocumentRepresentation,
    schema: TargetSchema,
    top_k: int = 5,
) -> RetrievalResult:
    """Chạy M2 hai tầng: Block Aggregator + thẻ vị trí 2D + Qwen3-Reranker MaxP + Weighted RRF."""
    units = build_retrieval_units(document)
    unit_map = {unit.id: unit for unit in units}

    if not units:
        return RetrievalResult(
            document_id=document.document_id,
            schema_id=schema.schema_id,
            retrieval_units=unit_map,
            results=[FieldRetrieval(field_id=f.id, evidence=[]) for f in schema.fields],
        )

    # Tính trước tọa độ và thẻ vị trí 2D (không làm thay đổi RetrievalUnit.text)
    pages: list[int] = []
    layout_headers: list[str] = []
    for unit in units:
        page, bbox = _unit_page_and_bbox(document, unit)
        pages.append(page)
        layout_headers.append(format_layout_header(page, document.total_pages, bbox))

    # Mốc biên không gian trung lập (4 khối đầu trang 1 + 3 khối cuối trang cuối)
    first_page_indices = [i for i, p in enumerate(pages) if p == 1][:BOUNDARY_HEAD_BLOCKS]
    last_page_indices = [i for i, p in enumerate(pages) if p == document.total_pages][-BOUNDARY_TAIL_BLOCKS:]
    boundary_indices = set(first_page_indices) | set(last_page_indices)

    # Mã hóa Tầng 1 một lần cho toàn tài liệu
    encoder = get_bi_encoder()
    segmented_texts = [segment_vietnamese_text(u.text) for u in units]
    unit_embeddings = encoder.encode(
        segmented_texts,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    corpus_tokens = [tokenize_for_bm25(u.text) for u in units]
    bm25 = BM25Okapi(corpus_tokens) if any(corpus_tokens) else None

    reranker = get_reranker()
    field_results: list[FieldRetrieval] = []

    for field in schema.fields:
        if _is_article_count_field(field):
            evidence = _select_article_count_evidence(units)
            field_results.append(FieldRetrieval(field_id=field.id, evidence=evidence))
            continue

        s1 = _stage1_scores(field, unit_embeddings, bm25)
        stage1_order = sorted(range(len(units)), key=lambda i: (-s1[i], i))
        stage1_rank = {idx: rank for rank, idx in enumerate(stage1_order, start=1)}

        if len(units) <= STAGE1_TOP_M:
            cand_indices = list(range(len(units)))
        else:
            cand_set = set(stage1_order[:STAGE1_TOP_M]) | boundary_indices
            cand_indices = sorted(cand_set)

        rerank_inputs = [(layout_headers[i], units[i].text) for i in cand_indices]
        query_text = f"{field.name}: {field.description}"
        s2_list = reranker.score_units_maxp(
            query_text,
            rerank_inputs,
            max_words=MAXP_MAX_WORDS,
            window_words=MAXP_WINDOW_WORDS,
            stride_words=MAXP_STRIDE_WORDS,
        )
        s2_map = {idx: float(sc) for idx, sc in zip(cand_indices, s2_list, strict=True)}

        stage2_order = sorted(
            cand_indices,
            key=lambda i: (-s2_map[i], stage1_rank[i], i),
        )
        stage2_rank = {idx: rank for rank, idx in enumerate(stage2_order, start=1)}

        rrf_scores = {
            idx: (
                RRF_STAGE2_WEIGHT / (RRF_K + stage2_rank[idx])
                + RRF_STAGE1_WEIGHT / (RRF_K + stage1_rank[idx])
            )
            for idx in cand_indices
        }

        final_order = sorted(
            cand_indices,
            key=lambda i: (-rrf_scores[i], stage2_rank[i], i),
        )[: max(1, top_k)]

        evidence = [
            CandidateEvidence(
                unit_id=units[idx].id,
                rank=rank,
                score=float(round(rrf_scores[idx], 6)),
            )
            for rank, idx in enumerate(final_order, start=1)
        ]
        field_results.append(FieldRetrieval(field_id=field.id, evidence=evidence))

    return RetrievalResult(
        document_id=document.document_id,
        schema_id=schema.schema_id,
        retrieval_units=unit_map,
        results=field_results,
    )