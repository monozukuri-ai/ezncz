"""Assemble a standalone NCZ file inspector from a wasm-pack no-modules build."""

from __future__ import annotations

import argparse
import json
from base64 import b64encode
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "examples/browser"


def build(package: Path, output: Path):
    glue = (package / "ezncz_wasm.js").read_text(encoding="utf-8")
    wasm = (package / "ezncz_wasm_bg.wasm").read_bytes()
    if "wasm_bindgen =" not in glue or not wasm.startswith(b"\0asm"):
        raise ValueError("expected an ezncz wasm-pack --target no-modules package")
    palette = json.loads((ROOT / "src/ezncz/palette.json").read_text(encoding="utf-8"))
    worker = glue + f"\nconst palette = {json.dumps(palette)};\n"
    worker += (SOURCES / "worker.js").read_text(encoding="utf-8")
    worker = worker.replace("@@WASM@@", b64encode(wasm).decode("ascii"))
    main = (SOURCES / "main.js").read_text(encoding="utf-8")
    if "</script" in (worker + main).lower():
        raise ValueError("unexpected script boundary")
    page = (SOURCES / "index.html").read_text(encoding="utf-8")
    page = page.replace("@@WORKER@@", worker).replace("@@MAIN@@", main)
    if "@@" in page:
        raise ValueError("unresolved placeholder")
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(f"{page}\n<!--\n{license_text}-->\n", encoding="utf-8")
    print(f"{output} ({output.stat().st_size:,} bytes)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=ROOT / "dist/wasm-inline")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/ezncz-viewer.html")
    args = parser.parse_args()
    build(args.package, args.output)
