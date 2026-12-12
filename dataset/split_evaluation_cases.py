#!/usr/bin/env python3
"""Assign document-level pilot/test splits for the evaluation cases.

By default this validates and previews the assignment without changing files.
Pass ``--apply`` to write it. The 50-document benchmark is split within each
manifest PDF type: five digital and five scanned documents become pilot, and
the remaining 40 documents become test. Every case for a document receives the
same split. A seed of 42 is used unless overridden.

The script only accepts an entirely unassigned CSV (the literal value
``null`` in every split cell); it refuses assigned or partially assigned
inputs so rerunning it cannot silently reshuffle an existing benchmark.
"""
from __future__ import annotations

import argparse
import csv
import os
import random
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

REQUIRED_CASE_COLUMNS = ("case_id", "doc_path", "schema_path", "annotation_path", "split")
REQUIRED_MANIFEST_COLUMNS = ("Đường dẫn tương đối", "Loại PDF")
SCHEMAS = {"schemas/S1.json", "schemas/S3.json", "schemas/S5.json"}
PDF_TYPES = ("digital", "scanned")
DOCUMENTS_PER_TYPE = 25
PILOT_PER_TYPE = 5


def read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None:
            raise ValueError(f"CSV has no header: {path}")
        if len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ValueError(f"CSV has duplicate column names: {path}")
        rows = list(reader)
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"CSV contains a row with missing or extra fields: {path}")
    return reader.fieldnames, rows


def normalized_path(value: str, source: str) -> str:
    value = value.replace("\\", "/")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".pdf":
        raise ValueError(f"Invalid relative PDF path in {source}: {value!r}")
    return value


def load_document_types(manifest_path: Path) -> dict[str, str]:
    columns, rows = read_csv(manifest_path)
    missing = set(REQUIRED_MANIFEST_COLUMNS) - set(columns)
    if missing:
        raise ValueError(f"Manifest lacks required columns {sorted(missing)!r}: {manifest_path}")

    document_types: dict[str, str] = {}
    for line, row in enumerate(rows, start=2):
        path = normalized_path(row["Đường dẫn tương đối"], f"{manifest_path}, line {line}")
        pdf_type = row["Loại PDF"]
        if path in document_types:
            raise ValueError(f"Duplicate document path in manifest: {path}")
        if pdf_type not in PDF_TYPES:
            raise ValueError(f"Unsupported PDF type {pdf_type!r} for {path}; expected digital or scanned")
        document_types[path] = pdf_type

    counts = Counter(document_types.values())
    if len(document_types) != 2 * DOCUMENTS_PER_TYPE or any(counts[t] != DOCUMENTS_PER_TYPE for t in PDF_TYPES):
        raise ValueError(
            "Expected exactly 50 unique manifest documents: 25 digital and 25 scanned; "
            f"found {len(document_types)} documents ({counts.get('digital', 0)} digital, "
            f"{counts.get('scanned', 0)} scanned)"
        )
    return document_types


def assign_splits(
    case_path: Path, manifest_path: Path, seed: int
) -> tuple[list[str], list[dict[str, str]], dict[str, str]]:
    columns, rows = read_csv(case_path)
    missing = set(REQUIRED_CASE_COLUMNS) - set(columns)
    if missing:
        raise ValueError(f"Evaluation CSV lacks required columns {sorted(missing)!r}: {case_path}")
    if not rows:
        raise ValueError(f"Evaluation CSV has no cases: {case_path}")

    for line, row in enumerate(rows, start=2):
        if row["split"] != "null":
            raise ValueError(
                f"Refusing to change existing or partial split assignments; line {line} has "
                f"split={row['split']!r} (expected literal 'null' in every row)"
            )

    document_types = load_document_types(manifest_path)
    cases_by_document: dict[str, list[dict[str, str]]] = defaultdict(list)
    seen_case_ids: set[str] = set()
    for line, row in enumerate(rows, start=2):
        if not row["case_id"] or row["case_id"] in seen_case_ids:
            raise ValueError(f"Empty or duplicate case_id at line {line}: {row['case_id']!r}")
        seen_case_ids.add(row["case_id"])
        doc_path = normalized_path(row["doc_path"], f"{case_path}, line {line}")
        if doc_path not in document_types:
            raise ValueError(f"Case references a document absent from manifest at line {line}: {doc_path}")
        if row["schema_path"] not in SCHEMAS:
            raise ValueError(f"Unexpected schema_path at line {line}: {row['schema_path']!r}")
        cases_by_document[doc_path].append(row)

    if set(cases_by_document) != set(document_types):
        missing_docs = sorted(set(document_types) - set(cases_by_document))
        unknown_docs = sorted(set(cases_by_document) - set(document_types))
        raise ValueError(f"Case/manifest document mismatch; missing={missing_docs}, unknown={unknown_docs}")
    if len(rows) != 3 * len(document_types):
        raise ValueError(f"Expected three cases for each of 50 documents (150 total); found {len(rows)} rows")
    for doc_path, cases in cases_by_document.items():
        schemas = [row["schema_path"] for row in cases]
        if len(cases) != 3 or set(schemas) != SCHEMAS or len(schemas) != len(set(schemas)):
            raise ValueError(f"Expected one S1, S3, and S5 case for {doc_path}; found {schemas!r}")

    rng = random.Random(seed)
    document_splits: dict[str, str] = {}
    for pdf_type in PDF_TYPES:
        paths = sorted(path for path, kind in document_types.items() if kind == pdf_type)
        rng.shuffle(paths)
        for index, doc_path in enumerate(paths):
            document_splits[doc_path] = "pilot" if index < PILOT_PER_TYPE else "test"

    for doc_path, cases in cases_by_document.items():
        for row in cases:
            row["split"] = document_splits[doc_path]
    return columns, rows, document_splits


def write_csv_atomic(path: Path, columns: list[str], rows: list[dict[str, str]]) -> None:
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=path.parent,
            prefix=f".{path.name}.", suffix=".tmp", delete=False
        ) as stream:
            temp_name = stream.name
            writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n", extrasaction="raise")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp_name, path)
    except OSError:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
        raise


def main(argv: list[str] | None = None) -> int:
    dataset_dir = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=dataset_dir / "evaluation_cases.csv",
                        help="evaluation cases CSV (default: next to this script)")
    parser.add_argument("--manifest", type=Path, default=dataset_dir / "manifest.csv",
                        help="dataset manifest CSV (default: next to this script)")
    parser.add_argument("--seed", type=int, default=42, help="deterministic random seed (default: 42)")
    parser.add_argument("--apply", action="store_true", help="write assignments; otherwise print a dry-run summary")
    args = parser.parse_args(argv)

    try:
        columns, rows, assignments = assign_splits(args.cases, args.manifest, args.seed)
        document_counts = Counter(assignments.values())
        case_counts = Counter(row["split"] for row in rows)
        print(f"Seed: {args.seed}")
        print(f"Document split: pilot={document_counts['pilot']}, test={document_counts['test']}")
        print(f"Case split: pilot={case_counts['pilot']}, test={case_counts['test']}")
        print(f"Pilot documents: {', '.join(sorted(p for p, split in assignments.items() if split == 'pilot'))}")
        if args.apply:
            write_csv_atomic(args.cases, columns, rows)
            print(f"Applied assignments to {args.cases}")
        else:
            print("Dry run only; pass --apply to write the CSV.")
    except (OSError, ValueError, csv.Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
