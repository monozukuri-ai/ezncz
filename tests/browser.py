"""Optional end-to-end checks for the single-file WASM inspector."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from python.samples import drawing, example, layers, text

ROOT = Path(__file__).resolve().parents[1]


def open_drawing(page, source):
    page.set_input_files("#file", source)
    page.wait_for_selector('#canvas[aria-busy="false"]', timeout=90000)
    assert not page.inner_text("#message"), page.inner_text("#message")
    expect(page.locator("#nav")).to_be_visible()
    assert page.locator("canvas").evaluate("""c => {
        const pixels = c.getContext("2d").getImageData(0,0,c.width,c.height).data;
        return pixels.some((v,i)=>i%4!==3 && v<215 && pixels[(i&~3)+3]>0);
    }"""), "blank canvas"


def file(data):
    return {"name": "test.ncz", "mimeType": "application/octet-stream", "buffer": data}


def check(page):
    page.set_input_files("#file", file(b"bad header"))
    expect(page.locator("#message")).to_contain_text("header")
    assert page.is_visible("#choose")
    open_drawing(page, file(example()))
    expect(page.locator("#numLayers")).to_have_text("3")
    expect(page.locator("#counts")).to_have_text("7 records · 2 GIS · 11 blocks")
    query = page.locator("#query")
    query.fill("100/1")
    query.press("Enter")
    expect(page.locator("#object")).to_have_text("POLYGON 100/1")
    record = json.loads(page.text_content("#data"))
    assert (
        record["geometry"]["area_xy"] == 1000 and record["attributes"]["key"] == "0001"
    )
    page.click("#none")
    expect(page.locator("#selection")).to_be_hidden()
    query.press("Enter")
    expect(page.locator("#hits")).to_contain_text("No matches")
    page.click("#all")
    query.fill("igde sokak")
    query.press("Enter")
    expect(page.locator("#object")).to_have_text("TEXT İğde Sokak")
    query.fill("#3")
    query.press("Enter")
    expect(page.locator("#hits")).to_have_text(re.compile("^1 of 1.*"))
    assert json.loads(page.text_content("#data"))["record_index"] == 3
    page.click("#clear")
    page.click("#fit")
    page.click("#in")
    expect(page.locator("#zoom")).to_have_text("150%")
    page.click("#fit")
    # The diagonal crosses the center of the screen, on a high-DPI canvas.
    page.locator("#canvas").click()
    expect(page.locator("#object")).to_have_text("LINE")
    page.fill("#filter", "parsel")
    assert page.locator("#layers label:visible").count() == 1
    page.set_viewport_size({"width": 390, "height": 844})
    expect(page.locator("#side")).to_be_hidden()
    page.click("#panel")
    expect(page.locator("#side")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#side")).to_be_hidden()
    page.set_viewport_size({"width": 1120, "height": 740})
    # Treat record strings as inert text, including markup and template delimiters.
    strange = "<script>oops</script> & @@MAIN@@"
    open_drawing(page, file(drawing(layers("x<y"), text(strange))))
    query.fill("oops")
    query.press("Enter")
    expect(page.locator("#object")).to_have_text("TEXT " + strange)
    assert not page.locator("#object script").count()


def corpus(page):
    for row in json.loads((ROOT / "tests/corpus.json").read_text("utf-8")):
        open_drawing(page, ROOT / ".internal/corpus" / row["name"])
        info = json.loads(page.text_content("#info"))
        assert info["counts"]["model_space"] == sum(row["model"].values())
        assert info["counts"]["gis"] == row["gis"]
        assert info["header"]["version"] == row["version"]
        assert info["block_count"] == row["blocks"]
        assert page.locator("#layers label").count() == row["layers"]
        print(row["name"], info["counts"]["model_space"], flush=True)


def main():
    if not __debug__:
        raise RuntimeError("run without -O")
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--channel", help="e.g. chrome for the installed Chrome browser")
    ap.add_argument("--corpus", action="store_true")
    args = ap.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=args.channel)
        page = browser.new_page(
            viewport={"width": 1120, "height": 740}, device_scale_factor=2
        )
        requests = []
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("request", lambda req: requests.append(req.url.split(":", 1)[0]))
        page.on(
            "console",
            lambda message: (
                errors.append(message.text) if message.type == "error" else None
            ),
        )
        page.goto((ROOT / "dist/ezncz-viewer.html").as_uri())
        check(page)
        if args.corpus:
            corpus(page)
        assert not errors, errors
        assert set(requests) <= {"file", "blob"}, requests
        print("Offline viewer passed", browser.version)
        browser.close()


if __name__ == "__main__":
    main()
