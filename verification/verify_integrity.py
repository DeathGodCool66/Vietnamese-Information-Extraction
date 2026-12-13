"""Read-only SHA-256 verification of the S5 snapshot. Requires Python 3.10+."""
import argparse
import hashlib
import re
import stat
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("test_s5.sha256")


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def files(root):
    # Reject links and Windows junctions rather than hashing data outside the tree.
    info = root.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Unexpected link: {root}")
    if stat.S_ISREG(info.st_mode):
        yield root
    elif stat.S_ISDIR(info.st_mode):
        for child in sorted(root.iterdir()):
            if child.name != ".git":
                yield from files(child)
    else:
        raise ValueError(f"Unsupported file: {root}")


def inventory(roots):
    return {
        f"{label}/{path.relative_to(root).as_posix()}": path
        for label, root in roots.items()
        for path in files(root)
    }


def read_manifest(path):
    records = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ((?:dataset|results)/.+)", line)
        if not match or match[2] in records:
            raise ValueError(f"Invalid or duplicate entry in {path}")
        records[match[2]] = match[1]
    if not all(any(k.startswith(prefix) for k in records) for prefix in ("dataset/", "results/")):
        raise ValueError("Incomplete manifest")
    return records


def verify(roots, expected):
    actual = inventory(roots)
    errors = 0
    for key in sorted(actual.keys() | expected.keys()):
        if key not in actual:
            reason = "MISSING"
        elif key not in expected:
            reason = "EXTRA"
        elif digest(actual[key]) != expected[key]:
            reason = "CHANGED"
        else:
            continue
        print(reason, key, file=sys.stderr)
        errors += 1
    if errors:
        print(f"FAIL: {errors} differences", file=sys.stderr)
        return 1
    print(f"OK: {len(actual)} files match {MANIFEST.name}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=REPO.parent / "dataset/main")
    parser.add_argument("--results", type=Path, default=REPO / "out/test_s5")
    parser.add_argument("--backup", type=Path, help="Check a snapshot instead of the live data")
    args = parser.parse_args()
    expected = read_manifest(MANIFEST)
    roots = {"dataset": args.dataset, "results": args.results}
    if args.backup:
        if read_manifest(args.backup / "SHA256SUMS.txt") != expected:
            raise ValueError("Backup manifest differs from the Git manifest")
        roots = {name: args.backup / name for name in roots}
    return verify(roots, expected)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(2)
