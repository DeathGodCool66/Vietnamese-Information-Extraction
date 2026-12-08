"""Run and compare selected M2 strategies on the predefined S5 pilot split."""

import argparse
import csv
import json
import os
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from dotenv import load_dotenv

from pipeline import (
    baseline,
    full_text,
    hybrid,
    sentence,
    sentence_minilm,
    sentence_qwen_reranker,
    sentence_window,
    sentence_window_minilm,
    sentence_window_minilm_percentile,
)
from src.contract.models import DocumentInput, DocumentRepresentation, TargetSchema
from src.main import run_pipeline
from src.modules.m1_document_processing.processor import process_document
from src.modules.m3_llm_extractor.llm_client import FLASH_LITE_MODEL
from src.modules.m4_grounding_verifier.gemini import DEFAULT_GEMINI_MODEL

VARIANTS = {
    "baseline": baseline.retrieve,
    "hybrid": hybrid.retrieve,
    "sentence": sentence.retrieve,
    "sentence_window": sentence_window.retrieve,
    "sentence_minilm": sentence_minilm.retrieve,
    "full_text": full_text.retrieve,
    "sentence_qwen_reranker": sentence_qwen_reranker.retrieve,
    "sentence_window_minilm": sentence_window_minilm.retrieve,
    "sentence_window_minilm_percentile": sentence_window_minilm_percentile.retrieve,
}
ARTIFACTS = ("m1.json", "m2.json", "m3.json", "m4.json", "final.json")


@dataclass(frozen=True)
class Case:
    id: str
    pdf: Path
    pdf_type: str
    annotation: Path


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, data) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_text(payload, encoding="utf-8")


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def load_cases(dataset: Path) -> tuple[TargetSchema, list[Case]]:
    schema_path = dataset / "schemas" / "S5.json"
    schema = TargetSchema.model_validate(read_json(schema_path))
    if schema.schema_id != "S5" or len(schema.fields) != 5:
        raise ValueError("Expected the benchmark S5 schema with five fields.")
    types = {row["Đường dẫn tương đối"]: row["Loại PDF"] for row in csv_rows(dataset / "manifest.csv")}
    cases = [
        Case(row["case_id"], dataset / row["doc_path"], types[row["doc_path"]], dataset / row["annotation_path"])
        for row in csv_rows(dataset / "evaluation_cases.csv")
        if row["split"] == "pilot" and (dataset / row["schema_path"]).resolve() == schema_path.resolve()
    ]
    if Counter(case.pdf_type for case in cases) != {"digital": 5, "scanned": 5}:
        raise ValueError("Expected five digital and five scanned cases in the S5 pilot split.")
    if len({case.id for case in cases}) != len(cases) or len({case.pdf for case in cases}) != len(cases):
        raise ValueError("The S5 pilot contains duplicate case IDs or PDFs.")
    for case in cases:
        if not case.pdf.is_file() or not case.annotation.is_file():
            raise FileNotFoundError(f"Missing PDF or annotation for {case.id}")
    return schema, cases


def run_cases(
    output: Path, schema: TargetSchema, cases: list[Case], variants: tuple[str, ...],
    reuse_m1_from: Path | None = None,
) -> None:
    for count, case in enumerate(cases, start=1):
        print(f"[{count}/{len(cases)}] {case.id} {case.pdf.name} ({case.pdf_type})", flush=True)
        source = DocumentInput(document_id=case.pdf.stem, source_path=str(case.pdf))
        m1_start = perf_counter()
        document = None
        m1_error = None
        cached_m1 = None
        try:
            if reuse_m1_from is None:
                document = process_document(source)
            else:
                cached_m1 = next(
                    (reuse_m1_from / case.id / variant / "m1.json"
                     for variant in VARIANTS
                     if (reuse_m1_from / case.id / variant / "m1.json").is_file()),
                    None,
                )
                if cached_m1 is None:
                    raise FileNotFoundError(f"No earlier M1 output for {case.id}")
                document = DocumentRepresentation.model_validate(read_json(cached_m1))
                if document.document_id != source.document_id:
                    raise ValueError(f"Earlier M1 output has the wrong document ID for {case.id}")
        except Exception as exc:
            m1_error = exc
        m1_seconds = perf_counter() - m1_start

        for variant in variants:
            retrieve = VARIANTS[variant]
            directory = output / case.id / variant
            directory.mkdir(parents=True, exist_ok=False)
            started = perf_counter()
            error = m1_error
            if document is not None:
                try:
                    run_pipeline(
                        source,
                        schema,
                        process_fn=lambda _source: document,
                        retrieve_fn=retrieve,
                        modules_output_dir=directory,
                        final_output=directory / "final.json",
                        checkpoint_stages=True,
                    )
                except Exception as exc:
                    error = exc

            artifacts = [name for name in ARTIFACTS if (directory / name).is_file()]
            next_stage = next((name for name in ARTIFACTS if name not in artifacts), None)
            failure = None
            if error is not None:
                message = str(error)
                if key := os.getenv("GEMINI_API_KEY"):
                    message = message.replace(key, "[redacted]")
                failure = {"type": type(error).__name__, "message": message}
            write_json(directory / "run.json", {
                "case_id": case.id,
                "schema_id": schema.schema_id,
                "document": str(case.pdf),
                "pdf_type": case.pdf_type,
                "variant": variant,
                "status": "ok" if error is None and next_stage is None else "failed",
                "artifacts": artifacts,
                "failed_stage": next_stage,
                "error": failure,
                "shared_m1_seconds": round(m1_seconds, 3) if reuse_m1_from is None else None,
                "m1_reused_from": str(cached_m1) if cached_m1 else None,
                "variant_seconds_excluding_m1": round(perf_counter() - started, 3),
            })
            status = f"stopped before {next_stage} ({failure['type'] if failure else 'incomplete'})" if next_stage else "completed"
            print(f"  {variant}: {status}", flush=True)


def canonical(text: str) -> str:
    text = unicodedata.normalize("NFC", text).casefold()
    return re.sub(r"\s*([/-])\s*", r"\1", " ".join(text.split()))


def matches(predictions: dict | None, field_id: str, label) -> bool | None:
    if predictions is None:
        return None
    if field_id not in predictions:
        return False
    predicted = predictions[field_id]
    if isinstance(predicted, str) and isinstance(label, str):
        return canonical(predicted) == canonical(label)
    return predicted == label


def text_spans(lines: list[dict], selected_ids: set[str]) -> list[str]:
    """Join consecutive selected source lines within one page."""
    spans: list[list[str]] = []
    previous = None
    for line in lines:
        position = (line["page"], line["reading_order"])
        if line["id"] not in selected_ids:
            previous = None
            continue
        if previous != (position[0], position[1] - 1):
            spans.append([])
        spans[-1].append(line["text"])
        previous = position
    return [canonical(" ".join(span)) for span in spans]


def count_evidence(evidence: list[str], spans: list[str]) -> int:
    return sum(any(canonical(quote) in span for span in spans) for quote in evidence if quote.strip())


def load_optional(directory: Path, name: str):
    path = directory / name
    return read_json(path) if path.is_file() else None


def measure_run(directory: Path, case: Case, schema: TargetSchema, labels: dict) -> list[dict]:
    m1 = load_optional(directory, "m1.json")
    m2 = load_optional(directory, "m2.json")
    m3 = load_optional(directory, "m3.json")
    m4 = load_optional(directory, "m4.json")
    final = load_optional(directory, "final.json")
    lines = sorted(m1["lines"].values(), key=lambda line: (line["page"], line["reading_order"])) if m1 else []
    full_text = text_spans(lines, {line["id"] for line in lines})
    candidates = {field["field_id"]: field["evidence"] for field in m2["results"]} if m2 else {}
    units = m2["retrieval_units"] if m2 else {}
    extracted = {field["field_id"]: field["value"] for field in m3["fields"]} if m3 else None
    checked = {field["field_id"]: field["status"] for field in m4["validation"]["fields"]} if m4 else {}
    rows = []
    for spec in schema.fields:
        field_id = spec.id
        label = labels[field_id]
        evidence = [quote for quote in label["evidence"] if quote.strip()]
        chosen = [units[item["unit_id"]] for item in candidates.get(field_id, [])]
        chosen_text = [canonical(unit["text"]) for unit in chosen]
        rows.append({
            "case": case.id, "pdf_type": case.pdf_type, "variant": directory.name, "field": field_id,
            "expected": label["value"],
            "m3_value": extracted.get(field_id) if extracted is not None else None,
            "m3_present": field_id in extracted if extracted is not None else None,
            "m3_correct": matches(extracted, field_id, label["value"]),
            "m4_status": checked.get(field_id),
            "final_value": final.get(field_id) if final is not None else None,
            "final_correct": matches(final, field_id, label["value"]),
            "gold_evidence": len(evidence),
            "evidence_in_m1": count_evidence(evidence, full_text) if m1 is not None else None,
            "evidence_in_m2": count_evidence(evidence, chosen_text) if m2 is not None else None,
            "candidate_count": len(chosen) if m2 is not None else None,
            "candidate_chars": sum(len(unit["text"]) for unit in chosen) if m2 is not None else None,
        })
    return rows


def write_analysis(
    output: Path, schema: TargetSchema, cases: list[Case], variant_roots: dict[str, Path]
) -> None:
    rows = []
    runs: dict[str, list[dict]] = {variant: [] for variant in variant_roots}
    for case in cases:
        labels = read_json(case.annotation)["fields"]
        for variant, root in variant_roots.items():
            directory = root / case.id / variant
            rows.extend(measure_run(directory, case, schema, labels))
            runs[variant].append(
                load_optional(directory, "run.json") or {"case_id": case.id, "status": "not_run"}
            )

    with (output / "fields.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    paired = {}
    for row in rows:
        paired.setdefault((row["case"], row["field"]), {})[row["variant"]] = row

    def shared(metric: str) -> list[dict]:
        return [pair for pair in paired.values() if all(row[metric] is not None for row in pair.values())]

    def sums(pairs: list[dict], variant: str, metric: str) -> int:
        return sum(pair[variant][metric] for pair in pairs)

    def table_row(label: str, values) -> str:
        return "| " + " | ".join((label, *values)) + " |"

    def fractions(pairs: list[dict], metric: str) -> list[str]:
        values = []
        for variant in variant_roots:
            denominator = sums(pairs, variant, "gold_evidence") if metric.startswith("evidence_") else len(pairs)
            values.append(f"{sums(pairs, variant, metric)}/{denominator}" if denominator else "—")
        return values

    m2_pairs = shared("evidence_in_m2")
    m3_pairs = shared("m3_correct")
    final_pairs = shared("final_correct")
    report = [
        "# So sánh các pipeline trên pilot S5",
        "",
        f"{len(cases)} tài liệu, 5 field mỗi tài liệu. M3 dùng {FLASH_LITE_MODEL}; "
        f"M4 dùng {DEFAULT_GEMINI_MODEL} khi cần sửa.",
        "",
        table_row("Chỉ số", variant_roots),
        table_row("---", ["---:"] * len(variant_roots)),
        table_row("Lượt hoàn thành", [
            f"{sum(r['status'] == 'ok' for r in runs[variant])}/{len(cases)}" for variant in variant_roots
        ]),
    ]
    for label, pairs, metric in (
        ("Đoạn bằng chứng tìm thấy trong M1", shared("evidence_in_m1"), "evidence_in_m1"),
        ("Đoạn bằng chứng xuất hiện trong một unit M2 được chọn", m2_pairs, "evidence_in_m2"),
        ("Field khớp nhãn ở M3", m3_pairs, "m3_correct"),
        ("Field khớp nhãn ở final", final_pairs, "final_correct"),
    ):
        report.append(table_row(label, fractions(pairs, metric)))
    if m2_pairs:
        report.append(table_row("Ký tự ứng viên M2 trung bình/field", [
            f"{sums(m2_pairs, variant, 'candidate_chars') / len(m2_pairs):.1f}"
            for variant in variant_roots
        ]))

    report.extend([
        "",
        "Các chỉ số chỉ dùng các case có đủ kết quả tương ứng ở mọi phương án. So khớp giá trị giữ "
        "phân biệt key thiếu và null; với chuỗi, bỏ khác biệt hoa thường và khoảng trắng, giữ nguyên "
        "định dạng ngày. Bằng chứng M2 được so khớp với text thật của từng unit đã chọn. Điều này "
        "tránh tính nhầm một đoạn văn bản chỉ vì một unit khác dùng chung ID dòng nguồn. Chỉ số này "
        "khắt khe hơn cách nối dòng nguồn trong báo cáo pilot đầu tiên. Số ký tự tính theo field.",
    ])
    for heading, dimension, groups in (
        ("Field", "field", [field.id for field in schema.fields]),
        ("Loại PDF", "pdf_type", ["digital", "scanned"]),
    ):
        report.extend([
            "",
            table_row(heading, [f"M2 {variant}" for variant in variant_roots]
                      + [f"Final {variant}" for variant in variant_roots]),
            table_row("---", ["---:"] * (len(variant_roots) * 2)),
        ])
        for group in groups:
            evidence = [pair for pair in m2_pairs if next(iter(pair.values()))[dimension] == group]
            values = [pair for pair in final_pairs if next(iter(pair.values()))[dimension] == group]
            report.append(table_row(group, fractions(evidence, "evidence_in_m2") + fractions(values, "final_correct")))

    if final_pairs:
        report.extend(["", "Thay đổi từ M3 đến final trên các cặp có kết quả đầy đủ"])
        for variant in variant_roots:
            stage_pairs = [pair[variant] for pair in final_pairs if pair[variant]["m3_correct"] is not None]
            improved = sum(not row["m3_correct"] and row["final_correct"] for row in stage_pairs)
            regressed = sum(row["m3_correct"] and not row["final_correct"] for row in stage_pairs)
            report.append(f"- {variant}: {improved} field từ sai thành đúng, {regressed} field từ đúng thành sai.")

    if failures := [
        (variant, run) for variant, results in runs.items() for run in results if run["status"] != "ok"
    ]:
        report.extend(["", "Các lượt chưa hoàn thành"])
        for variant, run in failures:
            failure = run.get("error") or {}
            report.append(
                f"- {run['case_id']} / {variant}: {run.get('failed_stage') or run['status']} "
                f"({failure.get('type', '—')})."
            )

    (output / "summary.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Analysis: {output / 'summary.md'}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Dataset folder containing evaluation_cases.csv.")
    parser.add_argument("--output-dir", type=Path, required=True, help="New directory for the run, or an existing run for analysis.")
    parser.add_argument("--env-file", type=Path, help="Load Gemini settings from this .env file.")
    parser.add_argument("--analyze-only", action="store_true", help="Summarize the JSON files already present.")
    parser.add_argument("--variant", action="append", choices=tuple(VARIANTS),
                        help="Repeat to select variants (default: baseline and hybrid).")
    parser.add_argument("--reuse-m1-from", type=Path,
                        help="Reuse M1 and compare with other variants from an earlier pilot directory.")
    parser.add_argument("--compare-with", action="append", type=Path, default=[],
                        help="Include saved results from another pilot directory; repeat as needed.")
    args = parser.parse_args()

    schema, cases = load_cases(args.dataset.resolve())
    output = args.output_dir.resolve()
    variants = tuple(dict.fromkeys(args.variant or ("baseline", "hybrid")))
    earlier = args.reuse_m1_from.resolve() if args.reuse_m1_from else None
    if earlier is not None and (not earlier.is_dir() or earlier == output):
        parser.error("--reuse-m1-from requires a different existing pilot directory")
    references = ([earlier] if earlier else []) + [root.resolve() for root in args.compare_with]
    if any(not root.is_dir() or root == output for root in references):
        parser.error("Comparison directories must exist and be different from --output-dir")
    if args.analyze_only:
        if not output.is_dir():
            parser.error("--analyze-only requires an existing output directory")
    else:
        if args.env_file is not None:
            if not args.env_file.is_file():
                parser.error("--env-file must be an existing file")
            load_dotenv(args.env_file)
        output.mkdir(parents=True, exist_ok=False)
        run_cases(output, schema, cases, variants, earlier)

    variant_roots = {}
    for variant in VARIANTS:
        if variant in variants:
            variant_roots[variant] = output
        else:
            for root in references:
                if any((root / case.id / variant / "run.json").is_file() for case in cases):
                    variant_roots[variant] = root
                    break
    write_analysis(output, schema, cases, variant_roots)


if __name__ == "__main__":
    main()
