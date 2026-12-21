"""Command line interface for reading and converting NCZ drawings."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from . import __version__, scan
from .document import Catalog, Document


def _summary(catalog: Catalog) -> dict:
    return {
        "version": catalog.version,
        "bytes": catalog.file_size,
        "blocks": len(catalog.blocks),
        "counts": catalog.counts,
        "header": asdict(catalog.header),
        "layers": [asdict(layer) for layer in catalog.layers],
        "definitions": len(catalog.definitions),
        "projection": asdict(catalog.projection),
        "named_blocks": list(catalog.metadata.named_blocks),
        "schemas": [
            {"source": t.source, "name": t.name, "columns": len(t.columns)}
            for t in catalog.metadata.schemas
        ],
        "references": len(catalog.metadata.references),
        "diagnostics": [asdict(d) for d in catalog.diagnostics],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ezncz", description=__doc__)
    parser.add_argument("--version", action="version", version=f"ezncz {__version__}")
    subs = parser.add_subparsers(dest="command", required=True)
    info = subs.add_parser("info", help="index an NCZ and print metadata as JSON")
    info.add_argument("input", type=Path)
    info.add_argument(
        "--decode",
        action="store_true",
        help="also decode model space and report geometry counts",
    )
    export = subs.add_parser(
        "convert", help="write DXF, SVG, HTML, PDF, GeoJSON or GeoPackage"
    )
    export.add_argument("input", type=Path)
    export.add_argument("output", type=Path)
    export.add_argument(
        "--layer",
        action="append",
        metavar="NAME",
        help="select a layer by exact name (repeatable)",
    )
    export.add_argument(
        "--strict",
        action="store_true",
        help="fail on any unknown or malformed geometry",
    )
    export.add_argument(
        "--source-crs",
        help="required for GeoJSON and GeoPackage, for example EPSG:5254",
    )
    export.add_argument(
        "--flat",
        action="store_true",
        help="write a DXF with all elevations set to zero",
    )
    export.add_argument(
        "--force", action="store_true", help="replace an existing output file"
    )
    return parser


def _convert(doc: Document, path: Path, args: argparse.Namespace) -> dict | None:
    ext = path.suffix.lower()
    if ext == ".dxf":
        report = doc.to_dxf(path, flat=args.flat)
        return {
            "written": report.written,
            "skipped": report.skipped,
            "approximations": report.approximations,
        }
    if ext == ".html":
        doc.to_html(path, title=args.input.name)
    elif ext == ".svg":
        doc.to_svg(path)
    elif ext == ".pdf":
        doc.to_pdf(path)
    elif ext == ".gpkg":
        return doc.to_geopackage(path, source_crs=args.source_crs)
    elif ext == ".geojson":
        doc.to_geojson(path, source_crs=args.source_crs)
    return None


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        c = scan(args.input)
        if args.command == "info":
            summary = _summary(c)
            if args.decode:
                doc = c.decode()
                summary.update(
                    geometry=doc.counts,
                    diagnostics=[asdict(d) for d in doc.diagnostics],
                )
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0

        dest = args.output
        ext = dest.suffix.lower()
        if ext not in {".dxf", ".svg", ".html", ".pdf", ".geojson", ".gpkg"}:
            parser.error("expected .dxf, .svg, .html, .pdf, .geojson or .gpkg")
        if dest.exists() and dest.samefile(args.input):
            parser.error("input and output refer to the same file")
        if (dest.exists() or dest.is_symlink()) and not args.force:
            parser.error("output exists, use --force to replace it")
        if args.flat and ext != ".dxf":
            parser.error("--flat applies only to DXF")
        if ext in {".geojson", ".gpkg"}:
            if not args.source_crs:
                parser.error("GeoJSON and GeoPackage require --source-crs")
        elif args.source_crs:
            parser.error("--source-crs applies only to GeoJSON and GeoPackage")
        doc = c.decode(layers=args.layer, strict=args.strict)
        for d in doc.diagnostics:
            print(f"warning [{d.code}] at {d.offset}: {d.message}", file=sys.stderr)
        # Backends may fail after writing part of their output. Keep the old
        # file intact until the new conversion is fully closed.
        with TemporaryDirectory(dir=dest.parent) as folder:
            temp = Path(folder) / dest.name
            result = _convert(doc, temp, args)
            if (dest.exists() or dest.is_symlink()) and not args.force:
                raise FileExistsError(f"output exists: {dest}")
            temp.replace(dest)
        if result is not None:
            print(json.dumps(result))
    except (ValueError, KeyError, ImportError, OSError, RuntimeError) as e:
        print(f"ezncz: {e}", file=sys.stderr)
        return 1
    return 0
