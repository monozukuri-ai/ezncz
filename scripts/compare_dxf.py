"""Compare source CAD XY and layer names with an independently supplied DXF.

Matching uses decimal rounding and preserves duplicates. Line and path direction
may change. Closed paths must begin at the same vertex. Ignore Z, display
styles and DXF blocks. Report text anchors separately from text content.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import ezdxf

import ezncz


def compare(doc, drawing, digits=6):
    source = defaultdict(Counter)
    target = defaultdict(Counter)
    skipped = Counter()
    ignored = Counter()

    def xy(p):
        return round(p[0], digits), round(p[1], digits)

    def path(points, closed):
        coords = tuple(map(xy, points))
        if closed and coords and coords[0] == coords[-1]:
            coords = coords[:-1]
        return bool(closed), min(coords, coords[::-1])

    def add(index, layer, typ, value):
        index[typ][(layer, value)] += 1

    def text(index, layer, point, s):
        add(index, layer, "TEXT", point)
        add(index, layer, "TEXT_exact", (point, s))
        add(index, layer, "TEXT_trimmed", (point, s.strip()))

    for e in doc:
        t = e.type
        if t == "POINT":
            add(source, e.layer, t, xy(e.position))
        elif t == "LINE":
            add(source, e.layer, t, path(e.points, False))
        elif t == "TEXT":
            text(source, e.layer, xy(e.position), e.text)
        elif t in ("POLYGON", "POLYLINE"):
            add(source, e.layer, "PATH", path(e.points, e.closed))
        elif t == "CIRCLE":
            add(source, e.layer, t, (xy(e.center), round(e.radius, digits)))
        elif t == "ARC":
            add(
                source,
                e.layer,
                t,
                (xy(e.center), round(e.radius, digits), xy(e.start), xy(e.end)),
            )
        else:
            skipped[t] += 1

    for item in drawing.modelspace():
        t = item.dxftype()
        d = item.dxf
        if t == "POINT":
            add(target, d.layer, t, xy(d.location))
        elif t == "LINE":
            add(target, d.layer, t, path((d.start, d.end), False))
        elif t == "TEXT":
            text(target, d.layer, xy(d.insert), d.text)
        elif t == "LWPOLYLINE" and not item.has_arc:
            add(target, d.layer, "PATH", path(item.vertices_in_wcs(), item.closed))
        elif t == "POLYLINE" and item.is_3d_polyline:
            add(target, d.layer, "PATH", path(item.points(), item.is_closed))
        elif t == "CIRCLE":
            add(target, d.layer, t, (xy(d.center), round(d.radius, digits)))
        elif t == "ARC":
            add(
                target,
                d.layer,
                t,
                (
                    xy(d.center),
                    round(d.radius, digits),
                    xy(item.start_point),
                    xy(item.end_point),
                ),
            )
        else:
            ignored[t] += 1

    keys = sorted(source.keys() | target.keys())
    return {
        "xy_decimal_places": digits,
        "results": {
            key: {
                "ncz": sum(source[key].values()),
                "dxf": sum(target[key].values()),
                "matched": sum((source[key] & target[key]).values()),
            }
            for key in keys
        },
        "uncompared_ncz": dict(skipped),
        "uncompared_dxf": dict(ignored),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--digits", type=int, choices=range(13), default=6)
    args = parser.parse_args()
    print(
        json.dumps(
            compare(
                ezncz.readfile(args.source), ezdxf.readfile(args.reference), args.digits
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
