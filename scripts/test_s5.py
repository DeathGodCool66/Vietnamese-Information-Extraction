"""Evaluate complete pipelines on the held-out S5 test split."""

import argparse
import csv
from pathlib import Path
from statistics import mean, median

from dotenv import load_dotenv
from filelock import FileLock, Timeout

from src.main import sum_token_usage
from scripts.pilot_s5 import (
    PIPELINES,
    completed,
    ensure_run_settings,
    load_cases,
    measure_run,
    read_json,
    run_cases,
)

DEFAULT_PIPELINES = ("hybrid", "sentence_window_minilm_percentile", "block_qwen_reranker", "full_text")
TIMINGS = ("m1_seconds", "m2_seconds", "m3_seconds", "m4_seconds", "pipeline_seconds", "runner_wait_seconds")
TOKEN_COUNTS = ("m3_prompt_tokens", "m3_total_tokens")


def schema_status(present, value, expected_type):
    if not present:
        return "missing"
    if value is None:
        return "null"
    matches = isinstance(value, str) if expected_type == "string" else type(value) in (int, float)
    return "valid" if matches else "invalid_type"


def write_csv(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def repeat_directory(output, repeat):
    return output / f"repeat_{repeat:02d}"


def token_usage_for_document(root, pipeline, case_id, run):
    retry_root = root / "attempts" / pipeline / case_id
    attempts = [
        path / "run.json" for path in retry_root.iterdir()
        if path.is_dir() and path.name.isdecimal()
    ] if retry_root.is_dir() else []
    calls = list(run["m3_usage"])
    # Legacy S5 runs issue one M3 prompt and stop at the first successful response.
    # Infer retries only within the completed run, before adding prior runner attempts.
    if run.get("status") == "ok" and calls and all("succeeded" not in c for c in calls):
        calls = [dict(call, succeeded=i == len(calls) - 1) for i, call in enumerate(calls)]
    unlogged_attempts = 0
    for path in attempts:
        # An interrupted attempt may have reached Gemini before writing run.json.
        if path.is_file():
            calls.extend(read_json(path)["m3_usage"])
        else:
            unlogged_attempts += 1

    totals = {}
    for key in ("prompt_tokens", "total_tokens"):
        totals[f"m3_{key}"] = None if unlogged_attempts else sum_token_usage(calls, key)
    return {
        "attempts": len(attempts) + 1,
        "attempts_without_usage_log": unlogged_attempts,
        "m3_calls": len(calls),
        "m3_calls_without_total_tokens": sum(
            call.get("succeeded") is not False and call["total_tokens"] is None for call in calls
        ),
        **totals,
    }


def collect_results(output, schema, cases, pipelines, repeats):
    documents = []
    fields = []
    types = {field.id: field.type for field in schema.fields}
    for repeat in range(1, repeats + 1):
        root = repeat_directory(output, repeat)
        for case in cases:
            labels = read_json(case.annotation)["fields"]
            for pipeline in pipelines:
                directory = root / pipeline / case.id
                if not completed(directory):
                    raise ValueError(f"Missing completed result for repeat {repeat}, {pipeline}, {case.id}.")
                record = read_json(directory / "run.json")
                final = read_json(directory / "final.json")
                rows = measure_run(directory, case, schema, labels, pipeline)
                for row in rows:
                    field_id = row["field"]
                    row["repeat"] = repeat
                    row["m3_schema_status"] = schema_status(row["m3_present"], row["m3_value"], types[field_id])
                    row["final_schema_status"] = schema_status(field_id in final, row["final_value"], types[field_id])
                fields.extend(rows)
                documents.append({
                    "repeat": repeat,
                    "variant": pipeline,
                    "case": case.id,
                    "pdf_type": case.pdf_type,
                    "m3_schema_valid": all(row["m3_schema_status"] in ("valid", "null") for row in rows),
                    "final_schema_valid": set(final) == types.keys()
                    and all(row["final_schema_status"] in ("valid", "null") for row in rows),
                    **token_usage_for_document(root, pipeline, case.id, record),
                    **{key: record[key] for key in TIMINGS},
                })
    return documents, fields


def fraction(numerator, denominator):
    return numerator / denominator if denominator else None


def format_count(numerator, denominator):
    return f"{numerator}/{denominator}" if denominator else "—"


def complete_stat(documents, key, statistic):
    values = [row[key] for row in documents]
    return statistic(values) if values and all(value is not None for value in values) else None


def evaluate_repeat(documents, fields):
    before = sum(row["m3_correct"] for row in fields)
    after = sum(row["final_correct"] for row in fields)
    gold = sum(row["gold_evidence"] for row in fields)
    hits = sum(row["evidence_in_m2"] for row in fields)
    valid_before = sum(row["m3_schema_valid"] for row in documents)
    valid_after = sum(row["final_schema_valid"] for row in documents)
    token_samples = {
        key: [row[key] for row in documents if row[key] is not None]
        for key in TOKEN_COUNTS
    }
    return {
        "repeat": documents[0]["repeat"],
        "variant": documents[0]["variant"],
        "documents": len(documents),
        "fields": len(fields),
        "gold_evidence": gold,
        "evidence_found": hits,
        "evidence_recall": fraction(hits, gold),
        "m3_exact_matches": before,
        "final_exact_matches": after,
        "m3_exact_match": fraction(before, len(fields)),
        "final_exact_match": fraction(after, len(fields)),
        "m3_schema_valid_documents": valid_before,
        "final_schema_valid_documents": valid_after,
        "m3_schema_valid_rate": fraction(valid_before, len(documents)),
        "final_schema_valid_rate": fraction(valid_after, len(documents)),
        "wrong_to_right": sum(not row["m3_correct"] and row["final_correct"] for row in fields),
        "right_to_wrong": sum(row["m3_correct"] and not row["final_correct"] for row in fields),
        **{f"median_{key}": complete_stat(documents, key, median) for key in TIMINGS},
        **{f"mean_{key}": mean(values) if values else None for key, values in token_samples.items()},
        **{f"{key}_documents_measured": len(values) for key, values in token_samples.items()},
        "m3_calls_without_total_tokens": sum(row["m3_calls_without_total_tokens"] for row in documents),
    }


def calculate_metrics(documents, fields):
    doc_groups = {}
    field_groups = {}
    for row in documents:
        doc_groups.setdefault((row["repeat"], row["variant"]), []).append(row)
    for row in fields:
        field_groups.setdefault((row["repeat"], row["variant"]), []).append(row)
    metrics = [evaluate_repeat(rows, field_groups[key]) for key, rows in doc_groups.items()]
    for row in metrics:
        repeat, name = row["repeat"], row["variant"]
        baseline = {item["case"]: item for item in doc_groups.get((repeat, "full_text"), [])}
        for key in TOKEN_COUNTS:
            pairs = [
                (item[key], baseline[item["case"]][key])
                for item in doc_groups[repeat, name]
                if item[key] is not None and item["case"] in baseline and baseline[item["case"]][key] is not None
            ]
            reference = sum(other for _, other in pairs)
            row[f"{key}_reduction_vs_full_text"] = (
                1 - sum(value for value, _ in pairs) / reference if reference else None
            )
            row[f"{key}_paired_documents"] = len(pairs)
    return metrics


def markdown_table(columns, rows):
    def line(values):
        return "| " + " | ".join(map(str, values)) + " |"

    return "\n".join([line(columns), line(["---"] * len(columns)), *(line(row) for row in rows)])


def percent(value):
    return f"{value:.1%}"


def format_metric(values, formatter):
    if any(value is None for value in values):
        return "—"
    result = formatter(mean(values))
    if len(values) > 1:
        result += f" ({formatter(min(values))}–{formatter(max(values))})"
    return result


def write_report(output, schema, cases, pipelines, repeats):
    documents, fields = collect_results(output, schema, cases, pipelines, repeats)
    metrics = calculate_metrics(documents, fields)
    write_csv(output / "documents.csv", documents)
    write_csv(output / "fields.csv", fields)
    write_csv(output / "metrics_by_run.csv", metrics)
    by_pipeline = {name: [row for row in metrics if row["variant"] == name] for name in pipelines}
    sections = [
        "# Thực nghiệm trên tập test S5",
        f"{len(cases)} PDF, {len(schema.fields)} trường mỗi PDF, {repeats} lượt cho mỗi pipeline.",
    ]
    if repeats > 1:
        sections.append("Các số đếm được cộng qua các lượt. Với token và thời gian, số ngoài ngoặc là trung bình qua các lượt, còn hai số trong ngoặc là mức thấp nhất và cao nhất.")

    def table(title, specs):
        sections.append(f"## {title}")
        columns = ["Pipeline", *(heading for heading, _, _ in specs)]
        sections.append(markdown_table(columns, [
            [name, *(format_metric([row[key] for row in runs], formatter) for _, key, formatter in specs)]
            for name, runs in by_pipeline.items()
        ]))

    quality_columns = (
        ("Độ phủ bằng chứng M2", "evidence_found", "gold_evidence"),
        ("Khớp nhãn trước M4", "m3_exact_matches", "fields"),
        ("Khớp nhãn sau M4", "final_exact_matches", "fields"),
        ("PDF tuân thủ schema trước M4", "m3_schema_valid_documents", "documents"),
        ("PDF tuân thủ schema sau M4", "final_schema_valid_documents", "documents"),
    )
    quality_rows = []
    for name, runs in by_pipeline.items():
        counts = [
            format_count(sum(run[numerator] for run in runs), sum(run[denominator] for run in runs))
            for _, numerator, denominator in quality_columns
        ]
        improved = sum(run["wrong_to_right"] for run in runs)
        regressed = sum(run["right_to_wrong"] for run in runs)
        quality_rows.append([name, *counts, improved, regressed])
    sections.append("## Chất lượng truy xuất và trích xuất")
    sections.append(markdown_table(
        ["Pipeline", *(heading for heading, _, _ in quality_columns), "Sai → đúng", "Đúng → sai"],
        quality_rows,
    ))
    table("Token M3 trung bình trên mỗi PDF", [
        ("Token đầu vào", "mean_m3_prompt_tokens", lambda value: f"{value:.1f}"),
        ("Tổng token tiêu thụ", "mean_m3_total_tokens", lambda value: f"{value:.1f}"),
        ("Giảm token đầu vào so với Full Text", "m3_prompt_tokens_reduction_vs_full_text", percent),
        ("Giảm tổng token so với Full Text", "m3_total_tokens_reduction_vs_full_text", percent),
    ])
    sections.append(
        "Token được cộng theo từng PDF. Mỗi lần gọi M3 thất bại được tính 0 token. "
        "Nếu lần gọi thành công thiếu số đo, PDF được loại khỏi phép tính tương ứng. "
        "Mức giảm so với Full Text tính trên các PDF có số đo ở cả hai pipeline."
    )
    for row in metrics:
        total = row["documents"]
        prompt = row["m3_prompt_tokens_documents_measured"]
        consumed = row["m3_total_tokens_documents_measured"]
        if prompt < total or consumed < total:
            sections.append(
                f"{row['variant']} (lượt {row['repeat']}): "
                f"{prompt}/{total} PDF có số đo đầu vào, {consumed}/{total} PDF có số đo tổng token."
            )
    if "full_text" not in pipelines or any(row["mean_m3_total_tokens"] is None for row in metrics):
        sections.append("Dấu — biểu thị không có đủ số đo để tính chỉ số hoặc thiếu đối chứng Full Text.")
    seconds = lambda value: f"{value:.3f}"
    table("Thời gian trung vị theo tài liệu (giây)", [
        ("M1", "median_m1_seconds", seconds),
        ("M2", "median_m2_seconds", seconds),
        ("M3", "median_m3_seconds", seconds),
        ("M4", "median_m4_seconds", seconds),
        ("Toàn pipeline", "median_pipeline_seconds", seconds),
        ("Chờ do runner", "median_runner_wait_seconds", seconds),
    ])
    sections.append(
        "Thời gian tính trên lượt thực thi hoàn thành của mỗi PDF. Toàn pipeline đo từ đầu M1 đến khi hoàn thành M4 "
        "và tách riêng thời gian chờ do runner. Thời gian module gồm các lần gọi lại bên trong module đó."
    )

    for title, column, groups in (
        ("theo trường", "field", [field.id for field in schema.fields]),
        ("theo loại PDF", "pdf_type", ["digital", "scanned"]),
    ):
        for metric in ("evidence", "exact_match"):
            if metric == "evidence":
                sections.append(f"## Độ phủ bằng chứng M2 {title}")
                numerator, denominator = "evidence_in_m2", "gold_evidence"
            else:
                sections.append(f"## Độ đúng đầu ra cuối {title}")
                numerator, denominator = "final_correct", None
            body = []
            for name in pipelines:
                values = []
                for group in groups:
                    subset = [row for row in fields if row["variant"] == name and row[column] == group]
                    total = sum(row[denominator] for row in subset) if denominator else len(subset)
                    values.append(format_count(sum(row[numerator] for row in subset), total))
                body.append([name, *values])
            sections.append(markdown_table(["Pipeline", *groups], body))

    (output / "summary.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
    print(f"[Test] Analysis: {output / 'summary.md'}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--pipeline", choices=tuple(PIPELINES), action="append",
                        help="Repeat this option to select pipelines. Defaults to Hybrid, MiniLM Window P75, Block Qwen and Full Text.")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--max-attempts", type=int, default=5)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--analyze-only", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1 or args.max_attempts < 1:
        parser.error("--repeats and --max-attempts must be positive")
    if args.env_file is not None:
        if not args.env_file.is_file():
            parser.error("--env-file must be an existing file")
        load_dotenv(args.env_file)
    output = args.output_dir.resolve()
    dataset = args.dataset.resolve()
    pipelines = tuple(dict.fromkeys(args.pipeline or DEFAULT_PIPELINES))
    try:
        schema, cases = load_cases(dataset, split="test")
        if args.analyze_only:
            if not output.is_dir():
                raise ValueError("--analyze-only requires an existing output directory")
        else:
            output.mkdir(parents=True, exist_ok=args.resume)
        with FileLock(output / ".test.lock", timeout=0):
            if not args.analyze_only:
                for repeat in range(1, args.repeats + 1):
                    directory = repeat_directory(output, repeat)
                    directory.mkdir(exist_ok=True)
                    print(f"[Test] Repeat {repeat}/{args.repeats}: {len(cases)} documents, {len(pipelines)} pipelines.", flush=True)
                    offset = (repeat - 1) % len(pipelines)
                    order = pipelines[offset:] + pipelines[:offset]
                    ensure_run_settings(directory, dataset, cases, order)
                    if remaining := run_cases(directory, schema, cases, order, max_attempts=args.max_attempts):
                        parser.exit(1, f"Repeat {repeat} has {remaining} incomplete pairs. Use --resume to continue.\n")
            write_report(output, schema, cases, pipelines, args.repeats)
    except Timeout:
        parser.exit(2, f"Another test process is using {output}.\n")
    except (KeyError, OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
