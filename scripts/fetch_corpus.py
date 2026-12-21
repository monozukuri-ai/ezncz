"""Download selected, hash-pinned public samples for local testing only."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests/corpus.json"
DEFAULT_DIR = ROOT / ".internal/corpus"


def check(data: bytes, row: dict, prefix: str = "") -> None:
    if len(data) != row[prefix + "bytes"]:
        raise ValueError(f"unexpected {prefix}size for {row['name']}")
    if hashlib.sha256(data).hexdigest() != row[prefix + "sha256"]:
        raise ValueError(f"unexpected {prefix}SHA-256 for {row['name']}")


def member(data: bytes, row: dict) -> bytes:
    # Never extract arbitrary archive paths. Two public samples are in RAR5.
    try:
        import libarchive
    except ImportError as exc:
        raise RuntimeError("use uv run --group corpus and install libarchive") from exc
    with libarchive.memory_reader(data) as archive:
        for entry in archive:
            if entry.pathname != row["member"]:
                continue
            if not entry.isfile or entry.size != row["bytes"]:
                raise ValueError("unexpected archive member")
            out = bytearray()
            for block in entry.get_blocks():
                if len(out) + len(block) > entry.size:
                    raise ValueError("archive member exceeds declared size")
                out.extend(block)
            return bytes(out)
    raise ValueError("archive member not found")


def fetch(row: dict, directory: Path) -> None:
    name = row["name"]
    if Path(name).name != name or not row["source"].startswith("https://"):
        raise ValueError("invalid manifest entry")
    target = directory / name
    if target.exists():
        check(target.read_bytes(), row)
        print(f"verified existing {name}")
        return
    prefix = "archive_" if "member" in row else ""
    request = Request(row["source"], headers={"User-Agent": "ezncz-corpus/0.1"})
    with urlopen(request, timeout=90) as response:
        if not response.url.startswith("https://"):
            raise ValueError("insecure redirect")
        data = response.read(row[prefix + "bytes"] + 1)
    check(data, row, prefix)
    if prefix:
        data = member(data, row)
        check(data, row)
    with target.open("xb") as stream:
        stream.write(data)
    print(f"verified and saved {name}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reference-dxf",
        action="store_true",
        help="include available third-party DXF comparisons",
    )
    parser.add_argument("--dir", type=Path, default=DEFAULT_DIR)
    parser.add_argument(
        "names", nargs="*", help="filenames in tests/corpus.json, default all"
    )
    args = parser.parse_args()
    rows = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if set(args.names) - {r["name"] for r in rows}:
        parser.error("unknown fixture name, see tests/corpus.json")
    args.dir.mkdir(parents=True, exist_ok=True)
    errors = 0
    for row in rows:
        if args.names and row["name"] not in args.names:
            continue
        try:
            fetch(row, args.dir)
            if args.reference_dxf and "reference_dxf" in row:
                fetch(row["reference_dxf"], args.dir)
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"{row['name']}: {exc}", file=sys.stderr)
            errors += 1
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
