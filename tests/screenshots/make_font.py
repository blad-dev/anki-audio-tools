"""Make the font of the pictures: font/*.ttf, two weights of "Snappy Shots".

    QT_QPA_PLATFORM=offscreen <a Python with PyQt6> tests/screenshots/make_font.py <tuffy_regular.ttf> <tuffy_bold.ttf>

The shapes are those of Tuffy (Thatcher Ulrich, Karoly Barta and Michael Evans, in the public domain; Debian's
package fonts-tuffy), redrawn as rectangles on a grid of 24 cells to the em. How much of a pixel a rectangle covers
leaves a renderer nothing to choose, unlike a curve or a slanted line, so every FreeType draws the same text; and
it can still be read. Run it again when a text of the add-on uses a character that is not in CHARACTERS: the
pictures show an empty box for it.
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QGuiApplication, QImage, QPainter, QPainterPath, QPolygonF, QRawFont

OUT = Path(__file__).resolve().parent / "font"
FAMILY = "Snappy Shots"
CHARACTERS = "".join(map(chr, range(0x20, 0x7F))) + "\u00a0§¦–—…≤≥→←−×·±•“”‘’©°✓▾" + "ШимосекаСрутШ"
GRID = 24  # cells to the em
CELL = 50  # font units to the cell
EM = GRID * CELL
ASCENT, DESCENT = 19, 5  # cells
# What Tuffy does not have, as polygons in cells above the baseline.
DRAWN = {
    "✓": [(2, 8), (4, 10), (8, 6), (17, 17), (19, 15), (8, 2)],
    "▾": [(4, 12), (16, 12), (10, 5)],
}
Box = tuple[int, int, int, int]  # left, bottom, right, top


def outline(font: QRawFont, character: str) -> tuple[QPainterPath, int]:
    """The character's shape and how many cells wide it is."""
    path = QPainterPath()
    if character in DRAWN:
        path.addPolygon(QPolygonF([QPointF(x, -y) for x, y in DRAWN[character]]))
        path.closeSubpath()
        return path, 20
    glyph = font.glyphIndexesForString(character)[0]
    if not glyph:
        raise SystemExit(f"{character!r} (U+{ord(character):04X}) is in neither the font nor DRAWN")
    return font.pathForGlyph(glyph), max(1, round(font.advancesForGlyphIndexes([glyph])[0].x()))


def boxes(path: QPainterPath) -> list[Box]:
    """The cells whose middle is inside, as rectangles: runs of cells, one with the same run above it."""
    left, size = GRID, GRID * 4
    image = QImage(size, size, QImage.Format.Format_Grayscale8)
    image.fill(0)
    painter = QPainter(image)
    painter.translate(left, GRID * 2)
    painter.fillPath(path, Qt.GlobalColor.white)
    painter.end()
    done: list[Box] = []
    above: dict[tuple[int, int], int] = {}  # a run (left, right) that goes on, and its top row
    for row in range(size + 1):
        inside = [row < size and image.pixelColor(x, row).value() > 127 for x in range(size)] + [False]
        edges = [x for x in range(size + 1) if inside[x] != (x > 0 and inside[x - 1])]
        runs = set(zip(edges[::2], edges[1::2], strict=True))
        for run in [run for run in above if run not in runs]:
            done.append((run[0] - left, GRID * 2 - row, run[1] - left, GRID * 2 - above.pop(run)))
        for run in runs:
            above.setdefault(run, row)
    return sorted(done)


def glyph_data(shape: list[Box]) -> bytes:
    if not shape:
        return b""
    # Clockwise, as TrueType fills them.
    points = [
        (x * CELL, y * CELL) for x1, y1, x2, y2 in shape for x, y in ((x1, y1), (x1, y2), (x2, y2), (x2, y1))
    ]  # fmt: skip
    xs, ys = [x for x, _ in points], [y for _, y in points]
    data = struct.pack(">5h", len(shape), min(xs), min(ys), max(xs), max(ys))
    data += b"".join(struct.pack(">H", 4 * index + 3) for index in range(len(shape))) + struct.pack(">H", 0)
    data += b"\x01" * len(points)  # each on the curve, its coordinates as 16-bit steps
    for values in (xs, ys):
        data += struct.pack(f">{len(values)}h", *(b - a for a, b in zip([0, *values], values, strict=False)))
    return data + b"\0" * (-len(data) % 4)


def character_map(codes: list[int]) -> bytes:
    """Format 4, a segment for each character: glyph 0 is the empty box, the characters follow in order."""
    ends = [*codes, 0xFFFF]
    deltas = [(index + 1 - code) % 65536 for index, code in enumerate(codes)] + [1]
    count = len(ends)
    power = 2 ** (count.bit_length() - 1)
    head = struct.pack(">4H", count * 2, power * 2, power.bit_length() - 1, (count - power) * 2)
    lists = [ends, [0], ends, deltas, [0] * count]
    body = head + b"".join(struct.pack(f">{len(values)}H", *values) for values in lists)
    return struct.pack(">HHHHI", 0, 1, 3, 1, 12) + struct.pack(">HHH", 4, len(body) + 6, 0) + body


def names(style: str) -> bytes:
    texts = {
        0: "Shapes from Tuffy, which is in the public domain",
        1: FAMILY,
        2: style,
        3: f"{FAMILY} {style}",
        4: f"{FAMILY} {style}",
        5: "Version 1.0",
        6: f"SnappyShots-{style}",
    }
    records, data = b"", b""
    for name, text in texts.items():
        encoded = text.encode("utf-16-be")
        records += struct.pack(">6H", 3, 1, 0x409, name, len(encoded), len(data))
        data += encoded
    return struct.pack(">3H", 0, len(texts), 6 + len(records)) + records + data


def checksum(data: bytes) -> int:
    data += b"\0" * (-len(data) % 4)
    return sum(struct.unpack(f">{len(data) // 4}I", data)) % 2**32


def font_file(source: Path, *, bold: bool) -> bytes:
    font = QRawFont(str(source), GRID, QGuiApplication.font().hintingPreference().PreferNoHinting)
    characters = sorted(set(CHARACTERS))
    missing: list[Box] = [(2, 0, 10, 1), (2, 16, 10, 17), (2, 1, 3, 16), (9, 1, 10, 16)]
    drawn = [(missing, 12)]
    for character in characters:
        path, width = outline(font, character)
        drawn.append((boxes(path), width))
    glyphs = [glyph_data(shape) for shape, _ in drawn]
    offsets = [0]
    for glyph in glyphs:
        offsets.append(offsets[-1] + len(glyph))
    every = [box for shape, _ in drawn for box in shape]
    bounds = [side(box[index] for box in every) * CELL for index, side in enumerate((min, min, max, max))]
    lefts = [min((box[0] for box in shape), default=0) * CELL for shape, _ in drawn]
    widths = [width * CELL for _, width in drawn]
    codes = [ord(character) for character in characters]
    weight, style = (700, "Bold") if bold else (400, "Regular")
    up, down = ASCENT * CELL, DESCENT * CELL
    mac_style, selection = (1, 0x20) if bold else (0, 0x40)
    most = max(len(shape) for shape, _ in drawn)
    tables = {
        "OS/2": struct.pack(
            ">HhHHH11h10s4I4sHHHhhhHHIIhhHHH", 4, sum(widths) // len(widths), weight, 5, 0,
            *(600, 600, 0, 100, 600, 600, 0, 400, 50, 300), 0, bytes(10), 1, 0, 0, 0, b"SNPY",
            selection, codes[0], codes[-1], up, -down, 0, up, down, 1, 0, 11 * CELL, 17 * CELL, 0, 32, 1,
        ),
        "cmap": character_map(codes),
        "glyf": b"".join(glyphs),
        "head": struct.pack(
            ">IIIIHHqq4hHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 0b1011, EM, 0, 0, *bounds, mac_style, 6, 2, 1, 0
        ),
        "hhea": struct.pack(
            ">Ihhh H hhh hhh 4h h H".replace(" ", ""), 0x10000, up, -down, 0, max(widths), min(lefts), 0, bounds[2],
            1, 0, 0, 0, 0, 0, 0, 0, len(drawn),
        ),
        "hmtx": b"".join(struct.pack(">Hh", *pair) for pair in zip(widths, lefts, strict=True)),
        "loca": struct.pack(f">{len(offsets)}I", *offsets),
        "maxp": struct.pack(">I14H", 0x10000, len(drawn), most * 4, most, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0),
        "name": names(style),
        "post": struct.pack(">IIhhIIIII", 0x30000, 0, -100, 50, 0, 0, 0, 0, 0),
    }  # fmt: skip
    count = len(tables)
    power = 2 ** (count.bit_length() - 1)
    head = struct.pack(">I4H", 0x10000, count, power * 16, power.bit_length() - 1, (count - power) * 16)
    records, data = b"", b""
    start = len(head) + 16 * count
    for tag, table in tables.items():
        records += struct.pack(">4s3I", tag.encode(), checksum(table), start + len(data), len(table))
        data += table + b"\0" * (-len(table) % 4)
    whole = head + records + data
    at = start + data.index(tables["head"]) + 8
    return whole[:at] + struct.pack(">I", (0xB1B0AFBA - checksum(whole)) % 2**32) + whole[at + 4 :]


if __name__ == "__main__":
    app = QGuiApplication(sys.argv[:1])
    OUT.mkdir(exist_ok=True)
    for source, name in zip(sys.argv[1:], ("regular", "bold"), strict=True):
        (OUT / f"snappy-shots-{name}.ttf").write_bytes(font_file(Path(source), bold=name == "bold"))
