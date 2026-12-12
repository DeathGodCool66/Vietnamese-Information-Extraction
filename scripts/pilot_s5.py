"""Run and compare independent pipelines on the predefined S5 pilot split."""

import argparse
import csv
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median
from time import perf_counter, sleep

import torch
from dotenv import load_dotenv
from filelock import FileLock, Timeout
from sentence_transformers.util import get_device_name

from pipeline import (
    baseline,
    block_qwen_reranker,
    full_text,
    hybrid,
    sentence,
    sentence_minilm,
    sentence_qwen_reranker,
    sentence_window,
    sentence_window_minilm,
    sentence_window_minilm_percentile,
)
from src.contract.models import DocumentInput, TargetSchema
from src.main import PipelineMetrics
from src.modules.m1_document_processing.scanned_pdf import select_paddleocr_device

PIPELINES = {
    "baseline": baseline.run,
    "hybrid": hybrid.run,
    "sentence": sentence.run,
    "sentence_window": sentence_window.run,
    "sentence_minilm": sentence_minilm.run,
    "full_text": full_text.run,
    "sentence_qwen_reranker": sentence_qwen_reranker.run,
    "sentence_window_minilm": sentence_window_minilm.run,
    "sentence_window_minilm_percentile": sentence_window_minilm_percentile.run,
    "block_qwen_reranker": block_qwen_reranker.run,
}
ARTIFACTS = ("m1.json", "m2.json", "m3.json", "m4.json", "final.json")
M3_REQUEST_SPACING_SECONDS = 4.6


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
    temporary = path.with_suffix(".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def load_cases(dataset: Path, *, split: str = "pilot") -> tuple[TargetSchema, list[Case]]:
    documents_per_type = {"pilot": 5, "test": 20}[split]
    schema_path = dataset / "schemas" / "S5.json"
    schema = TargetSchema.model_validate(read_json(schema_path))
    if schema.schema_id != "S5" or len(schema.fields) != 5:
        raise ValueError("Expected the benchmark S5 schema with five fields.")
    types = {row["Đường dẫn tương đối"]: row["Loại PDF"] for row in csv_rows(dataset / "manifest.csv")}
    cases = [
        Case(row["case_id"], dataset / row["doc_path"], types[row["doc_path"]], dataset / row["annotation_path"])
        for row in csv_rows(dataset / "evaluation_cases.csv")
        if row["split"] == split and (dataset / row["schema_path"]).resolve() == schema_path.resolve()
    ]
    if Counter(case.pdf_type for case in cases) != {"digital": documents_per_type, "scanned": documents_per_type}:
        raise ValueError(f"Expected {documents_per_type} digital and {documents_per_type} scanned cases in the S5 {split} split.")
    if len({case.id for case in cases}) != len(cases) or len({case.pdf for case in cases}) != len(cases):
        raise ValueError(f"The S5 {split} split contains duplicate case IDs or PDFs.")
    for case in cases:
        if not case.pdf.is_file() or not case.annotation.is_file():
            raise FileNotFoundError(f"Missing PDF or annotation for {case.id}")
    return schema, cases


def completed(directory: Path) -> bool:
    record = load_optional(directory, "run.json")
    return bool(isinstance(record, dict) and record.get("status") == "ok"
                and all((directory / name).is_file() for name in ARTIFACTS))


def saved_run_directory(root: Path, variant: str, case_id: str) -> Path:
    """Find a new run or an existing pilot saved in the earlier layout."""
    current = root / variant / case_id
    legacy = root / case_id / variant
    return legacy if legacy.is_dir() and not current.exists() else current


def archive_incomplete(output: Path, directory: Path) -> None:
    if not directory.exists():
        return
    archive = output / "attempts" / directory.parent.name / directory.name
    if not all(path.resolve().is_relative_to(output.resolve()) for path in (directory, archive)):
        raise ValueError("Attempt paths must stay inside the pilot output directory.")
    archive.mkdir(parents=True, exist_ok=True)
    number = max((int(path.name) for path in archive.iterdir() if path.name.isdecimal()), default=0)
    directory.rename(archive / str(number + 1))


def run_attempt(
    output: Path, schema: TargetSchema, case: Case, variant: str,
    wait_for_m3: Callable[[], None],
) -> None:
    directory = output / variant / case.id
    archive_incomplete(output, directory)
    directory.mkdir(parents=True)
    source = DocumentInput(document_id=case.pdf.stem, source_path=str(case.pdf))
    metrics = PipelineMetrics(before_extraction=wait_for_m3)
    started = perf_counter()
    error = None
    try:
        PIPELINES[variant](
            source,
            schema,
            modules_output_dir=directory,
            final_output=directory / "final.json",
            checkpoint_stages=True,
            metrics=metrics,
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
    status = "ok" if error is None and next_stage is None else "failed"
    write_json(directory / "run.json", {
        "case_id": case.id,
        "schema_id": schema.schema_id,
        "document": str(case.pdf),
        "pdf_type": case.pdf_type,
        "variant": variant,
        "status": status,
        "artifacts": artifacts,
        "failed_stage": next_stage,
        "error": failure,
        "m1_seconds": metrics.m1_seconds,
        "m2_seconds": metrics.m2_seconds,
        "m3_seconds": metrics.m3_seconds,
        "m4_seconds": metrics.m4_seconds,
        "pipeline_seconds": metrics.pipeline_seconds,
        "runner_wait_seconds": round(metrics.runner_wait_seconds, 6),
        "attempt_seconds": round(perf_counter() - started, 6),
        "m3_prompt_tokens": metrics.sum_m3_usage("prompt_tokens"),
        "m3_total_tokens": metrics.sum_m3_usage("total_tokens"),
        "m3_usage": metrics.m3_usage,
    })
    print(f"  {case.id} / {variant}: {status}" + (f" ({next_stage})" if next_stage else ""), flush=True)


def run_cases(
    output: Path, schema: TargetSchema, cases: list[Case], variants: tuple[str, ...],
    *, max_attempts: int = 1,
) -> int:
    pending = {
        variant: [case for case in cases if not completed(output / variant / case.id)]
        for variant in variants
    }
    last_m3_start = -float("inf")

    def wait_for_m3() -> None:
        nonlocal last_m3_start
        sleep(max(0, last_m3_start + M3_REQUEST_SPACING_SECONDS - perf_counter()))
        last_m3_start = perf_counter()

    for attempt in range(1, max_attempts + 1):
        remaining = sum(map(len, pending.values()))
        if not remaining:
            break
        if attempt > 1:
            delay = min(120, 15 * 2 ** (attempt - 2))
            print(f"[Pilot] Waiting {delay}s before retrying.", flush=True)
            sleep(delay)
        print(f"[Pilot] Attempt {attempt}/{max_attempts}: {remaining} pending pairs", flush=True)
        for variant, pending_cases in pending.items():
            if not pending_cases:
                continue
            print(f"[Pilot] {variant}: {len(pending_cases)} documents to run.", flush=True)
            for case in pending_cases:
                run_attempt(output, schema, case, variant, wait_for_m3)
            pending[variant] = [case for case in pending_cases if not completed(output / variant / case.id)]
    remaining = sum(map(len, pending.values()))
    print(f"[Pilot] Completed {len(cases) * len(variants) - remaining}/{len(cases) * len(variants)} pairs.", flush=True)
    return remaining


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
    try:
        return read_json(path)
    except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
        return None


def measure_run(directory: Path, case: Case, schema: TargetSchema, labels: dict, variant: str) -> list[dict]:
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
            "case": case.id, "pdf_type": case.pdf_type, "variant": variant, "field": field_id,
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
            directory = saved_run_directory(root, variant, case.id)
            rows.extend(measure_run(directory, case, schema, labels, variant))
            run = load_optional(directory, "run.json") or {}
            status = "ok" if completed(directory) else (
                "failed" if run.get("status") == "failed" else "incomplete" if directory.exists() else "not_run"
            )
            runs[variant].append({**run, "case_id": case.id, "status": status})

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

    def fraction(pairs: list[dict], variant: str, metric: str) -> str:
        denominator = sums(pairs, variant, "gold_evidence") if metric.startswith("evidence_") else len(pairs)
        return f"{sums(pairs, variant, metric)}/{denominator}" if denominator else "—"

    m1_pairs = shared("evidence_in_m1")
    m2_pairs = shared("evidence_in_m2")
    m3_pairs = shared("m3_correct")
    final_pairs = shared("final_correct")
    report = [
        "# So sánh các pipeline trên pilot S5",
        "",
        f"{len(cases)} tài liệu, {len(schema.fields)} trường mỗi tài liệu.",
        "",
        table_row("Pipeline", [
            "Hoàn thành", "Bằng chứng M1", "Bằng chứng M2", "Đúng M3", "Đúng cuối",
            "Ký tự M2/field", "M2 (giây)", "Token M3",
        ]),
        table_row("---", ["---:"] * 8),
    ]
    for variant, records in runs.items():
        successful = [run for run in records if run["status"] == "ok"]
        timing = [run["m2_seconds"] for run in successful if run.get("m2_seconds") is not None]
        tokens = [run["m3_prompt_tokens"] for run in successful if run.get("m3_prompt_tokens") is not None]
        report.append(table_row(variant, [
            f"{len(successful)}/{len(cases)}",
            fraction(m1_pairs, variant, "evidence_in_m1"),
            fraction(m2_pairs, variant, "evidence_in_m2"),
            fraction(m3_pairs, variant, "m3_correct"),
            fraction(final_pairs, variant, "final_correct"),
            f"{sums(m2_pairs, variant, 'candidate_chars') / len(m2_pairs):.1f}" if m2_pairs else "—",
            f"{median(timing):.3f} (n={len(timing)})" if timing else "—",
            f"{mean(tokens):.2f} (n={len(tokens)})" if tokens else "—",
        ]))

    report.extend([
        "",
        "Bằng chứng M2 được tính khi đoạn nhãn xuất hiện trong nội dung của một unit đã chọn. "
        "Khi chấm field, khóa vắng và giá trị null được xử lý riêng. Chuỗi được chuẩn hóa khoảng "
        "trắng và chữ hoa, chữ thường. Định dạng ngày được giữ nguyên.",
        "",
        "Thời gian M2 là trung vị và token đầu vào M3 là trung bình theo tài liệu. "
        "Ký hiệu n cho biết số lượt có số đo của từng pipeline.",
        "",
        "Các bảng dưới ghi độ phủ bằng chứng M2 và số field đúng ở đầu ra cuối trong mỗi ô.",
    ])
    for heading, dimension, groups in (
        ("Field", "field", [field.id for field in schema.fields]),
        ("Loại PDF", "pdf_type", ["digital", "scanned"]),
    ):
        report.extend([
            "",
            f"### Theo {heading.lower()}",
            "",
            table_row("Pipeline", groups),
            table_row("---", ["---:"] * len(groups)),
        ])
        evidence_by_group = {
            group: [pair for pair in m2_pairs if next(iter(pair.values()))[dimension] == group]
            for group in groups
        }
        correct_by_group = {
            group: [pair for pair in final_pairs if next(iter(pair.values()))[dimension] == group]
            for group in groups
        }
        for variant in variant_roots:
            report.append(table_row(variant, [
                f"{fraction(evidence_by_group[group], variant, 'evidence_in_m2')} · "
                f"{fraction(correct_by_group[group], variant, 'final_correct')}"
                for group in groups
            ]))

    if final_pairs:
        report.extend(["", "### Thay đổi từ module 3 đến đầu ra cuối", ""])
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


def ensure_run_settings(
    output: Path, dataset: Path, cases: list[Case], variants: tuple[str, ...],
) -> None:
    pending = any(not completed(output / variant / case.id) for variant in variants for case in cases)
    setup_path = output / "setup.json"
    saved = read_json(setup_path) if setup_path.is_file() else None

    def digest(path: Path) -> str:
        return hashlib.sha256(path.read_bytes()).hexdigest()

    settings = {
        "schema_sha256": digest(dataset / "schemas" / "S5.json"),
        "case_pdfs": {case.id: digest(case.pdf) for case in cases},
        "execution": "independent_pipelines",
    }
    if saved is not None and any(saved.get(key) != value for key, value in settings.items()):
        raise ValueError("Pilot output already belongs to different inputs or an incompatible execution layout. Choose another output directory.")
    if not pending:
        return
    if saved is None and any((output / case.id).exists() for case in cases):
        raise ValueError("This output contains an older run. Use --analyze-only or choose another output directory.")
    if not os.getenv("GEMINI_API_KEY", "").strip():
        raise ValueError("Set GEMINI_API_KEY in the environment or .env before running the pilot.")
    if "sentence_qwen_reranker" in variants and not torch.cuda.is_available():
        raise ValueError("The Qwen variant requires the notebook runner's Python to have PyTorch with CUDA.")
    local_devices = {
        "sentence_transformers": get_device_name(),
        "vietocr": "cuda" if torch.cuda.is_available() else "cpu",
        "paddleocr": select_paddleocr_device(),
    }
    if saved is not None and saved.get("devices") != local_devices:
        raise ValueError(f"The previous pilot used {saved.get('devices')}. The current runtime uses {local_devices}.")
    print(f"[Pilot] Devices: {local_devices}", flush=True)
    saved_variants = saved["variants"] if saved is not None else []
    recorded_variants = list(dict.fromkeys((*saved_variants, *variants)))
    if saved is None or recorded_variants != saved_variants:
        write_json(setup_path, {**settings, "variants": recorded_variants, "devices": local_devices})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Dataset folder containing evaluation_cases.csv.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory for pilot artifacts and analysis.")
    parser.add_argument("--env-file", type=Path, help="Load Gemini settings from this .env file.")
    parser.add_argument("--analyze-only", action="store_true", help="Summarize the JSON files already present.")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--variant", action="append", choices=tuple(PIPELINES),
                           help="Repeat to select variants (default: baseline and hybrid).")
    selection.add_argument("--all-variants", action="store_true", help="Run every registered pipeline.")
    parser.add_argument("--resume", action="store_true", help="Keep completed pairs in an existing output directory.")
    parser.add_argument("--max-attempts", type=int, default=1, help="Attempts per pending pair, including the first.")
    parser.add_argument("--require-complete", action="store_true", help="Exit with an error if any selected pair did not finish.")
    parser.add_argument("--compare-with", action="append", type=Path, default=[],
                        help="Include saved results from another pilot directory; repeat as needed.")
    args = parser.parse_args()

    if args.max_attempts < 1:
        parser.error("--max-attempts must be positive")
    dataset = args.dataset.resolve()
    schema, cases = load_cases(dataset)
    output = args.output_dir.resolve()
    variants = tuple(PIPELINES) if args.all_variants else tuple(dict.fromkeys(args.variant or ("baseline", "hybrid")))
    references = [root.resolve() for root in args.compare_with]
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
        output.mkdir(parents=True, exist_ok=args.resume)

    variant_roots = {}
    for variant in PIPELINES:
        if variant in variants:
            variant_roots[variant] = output
        else:
            for root in references:
                if any((saved_run_directory(root, variant, case.id) / "run.json").is_file() for case in cases):
                    variant_roots[variant] = root
                    break
    try:
        with FileLock(output / ".pilot.lock", timeout=0):
            if not args.analyze_only:
                ensure_run_settings(output, dataset, cases, variants)
                remaining = run_cases(output, schema, cases, variants, max_attempts=args.max_attempts)
                if args.require_complete and remaining:
                    parser.exit(1, f"{remaining} pilot pairs are still incomplete. See run.json and run.log in {output}.\n")
            write_analysis(output, schema, cases, variant_roots)
    except Timeout:
        parser.exit(2, f"Another pilot process is using {output}\n")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
