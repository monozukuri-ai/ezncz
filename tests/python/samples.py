"""Minimal byte sequences for tests. These are not complete native projects."""

from __future__ import annotations

from struct import pack, pack_into


def name(s, slot=None):
    b = s.encode("cp1254")
    assert len(b) < (slot or 256)
    return (bytes([len(b)]) + b).ljust(slot or 0, b"\x00")


def block(kind, content=b""):
    return pack("<BI", kind, len(content)) + content


def drawing(*blocks, version="8.5.0", count=0):
    h = bytearray(120)
    rest = block(25, name(version)) + b"".join(blocks)
    pack_into("<I", h, 0, 125 + len(rest))
    pack_into("<4dI", h, 44, 30, 10, 60, 70, count)
    return block(1, h) + rest


def layers(*names, short=False):
    b = bytearray(13)
    pack_into("<H", b, 0 if short else 11, len(names))
    for i, s in enumerate(names):
        b.extend(pack("<I", 252 + i) + name(s, 21) + pack("<HH", 4 + i, 1))
    return block(6, b[:-4] if short else b)


def meta(key, body):
    return block(28, name(key, 11) + body)


def xyz(x, y, z=0):
    return pack("<ddf", y, x, z)


def record(
    typ,
    content=b"",
    *,
    layer=0,
    pos=(10, 30, 1),
    box=None,
    attrs=None,
    sample=False,
    style=0,
    color=0,
    width=0.0,
):
    h = bytearray(81)
    h[0:3] = bytes([typ, typ, layer])
    h[3:23] = xyz(*pos)
    pack_into("<H", h, 28, style)
    h[32] = color
    pack_into("<f", h, 41, width)
    x, y, *_ = pos
    x1, y1, x2, y2 = box or (x, y, x, y)
    pack_into("<dddd", h, 45, y1, x1, y2, x2)
    if attrs is not None:
        h.extend(name(attrs[0], 11 + int(sample)) + name(attrs[1], 17 - int(sample)))
    return block(22 if attrs is not None else 21, h + content)


def text(s, **kw):
    return record(5, pack("<ffBBB", 2, 0.25, 77, 1, 3) + name(s), **kw)


def path(points, label="", flags=0, *, path_value=0.0, **kw):
    cols = list(zip(*points))
    box = min(cols[0]), min(cols[1]), max(cols[0]), max(cols[1])
    data = name(label, 15) + pack("<Id", flags, path_value)
    return record(
        7, data + b"".join(pack("<ddd", y, x, z) for x, y, z in points), box=box, **kw
    )


def extra(typ, s):
    content = bytes([typ, 0]) + name(s)
    return block(33, pack("<I", 4 + len(content)) + content)


def insert(label, sx=1.0, sy=1.0, **kw):
    return record(13, name(label, 35) + pack("<IIddd", 10, 1, 0.5, sx, sy), **kw)


def definition(label, *items):
    return block(15, name(label)) + b"".join(items) + block(16)


def smart_fields():
    def var(s):
        b = s.encode("utf8")
        n = len(b)
        return (bytes([n]) if n < 128 else bytes([(n & 127) | 128, n >> 7])) + b

    fields = var("adi") + b"\x12" + var("İstanbul " * 15) + var("Adı") + bytes(7)
    return smart(b"\xff\xff\x0f\x10" + pack("<I", 1) + fields + bytes(4))


def smart(content):
    data = bytearray(
        record(15, pack("<ff", 1.25, 0.5) + bytes(41) + content, box=(10, 30, 11, 31))
    )
    pack_into("<I", data, 1, len(data) - 86)
    pack_into("<iI", data, 110, -2, len(data) - 110)
    return bytes(data)


def example():
    return drawing(
        layers("0", "PARSEL", "YAZI"),
        record(1, name("P.1", 23), pos=(10, 30, 1)),
        record(2, xyz(60, 50, 2), box=(10, 30, 60, 50), layer=1, attrs=("YOL", "K-1")),
        path(
            [(10, 30, 0), (60, 30, 0), (60, 50, 0), (10, 50, 0)],
            "100/1",
            3,
            layer=1,
            attrs=("ADA", "0001"),
        ),
        text("İğde Sokak", pos=(18, 40, 0), layer=2),
        record(3, pack("<d", 2), pos=(26, 36, 0), layer=1),
        record(4, pack("<d10xdd", 4, 0.0, 1.5), pos=(45, 36, 0), layer=1),
        record(6, pack("<ffHB", 3, 0.2, 300, 2), pos=(38, 43, 0)),
        record(14, pos=(0, 0, 0)),
        count=7,
    )


if __name__ == "__main__":
    import sys

    sys.stdout.buffer.write(example())
