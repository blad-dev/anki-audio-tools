"""Pictures as files and arrays: reading, writing and comparing them.

Two pictures are alike when they have the same size and at most PIXELS of their pixels differ by more than LEVEL in
a colour channel. On one machine they are equal to the last bit. The tolerance is for other machines: Chromium's
renderer picks its code by the processor, which rounds a blended edge of an icon or a pitch line another way. A
changed colour, a control that moved by a pixel or a missing element differs in many more pixels, and by more.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import numpy as np
from PyQt6.QtGui import QImage, QPixmap

LEVEL = 12  # of 255
PIXELS = 12


def pixels(image: QImage | QPixmap) -> np.ndarray:
    """Height x width x RGB."""
    if isinstance(image, QPixmap):
        image = image.toImage()
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    bits = image.constBits()
    assert bits is not None
    rows = np.frombuffer(bits.asstring(image.sizeInBytes()), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, : image.width() * 3].reshape(image.height(), image.width(), 3).copy()


def read(path: Path) -> np.ndarray | None:
    return pixels(QImage(str(path))) if path.exists() else None


def write(path: Path, picture: np.ndarray) -> None:
    """The smallest of three PNGs: flat areas pack best unfiltered, and with a palette when 256 colours are enough."""
    height, width, _ = picture.shape
    flat = picture.reshape(-1, 3).astype(np.uint32)
    colours, index = np.unique(flat[:, 0] << 16 | flat[:, 1] << 8 | flat[:, 2], return_inverse=True)
    if len(colours) <= 256:
        palette = b"".join(int(colour).to_bytes(3, "big") for colour in colours)
        rows, kind, extra = index.astype(np.uint8).reshape(height, width), 3, _chunk(b"PLTE", palette)
    else:
        rows, kind, extra = picture.reshape(height, width * 3), 2, b""
    plain = np.hstack([np.zeros((height, 1), np.uint8), rows])
    above = np.vstack([np.zeros((1, rows.shape[1]), np.uint8), rows[:-1]])
    up = np.hstack([np.full((height, 1), 2, np.uint8), rows - above])
    data = min((zlib.compress(way.tobytes(), 9) for way in (plain, up)), key=len)
    header = struct.pack(">IIBBBBB", width, height, 8, kind, 0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + extra + _chunk(b"IDAT", data) + _chunk(b"IEND", b"")
    )


def _chunk(name: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))


def difference(approved: np.ndarray, new: np.ndarray) -> str:
    """What differs, or "" when the pictures are alike."""
    if approved.shape != new.shape:
        (old_height, old_width, _), (height, width, _) = approved.shape, new.shape
        return f"is {width}x{height}, approved {old_width}x{old_height}"
    changed = _changed(approved, new)
    count = int(changed.sum())
    if count <= PIXELS:
        return ""
    ys, xs = np.nonzero(changed)
    return f"{count} pixels differ, within x {xs.min()}-{xs.max()}, y {ys.min()}-{ys.max()}"


def marked(approved: np.ndarray, new: np.ndarray) -> np.ndarray:
    """The new picture, faded, with what differs in red; outside the smaller one, everything does."""
    height, width = (max(a, b) for a, b in zip(approved.shape[:2], new.shape[:2], strict=True))
    changed = np.ones((height, width), bool)
    both = tuple(slice(min(a, b)) for a, b in zip(approved.shape[:2], new.shape[:2], strict=True))
    changed[both] = _changed(approved[both], new[both])
    shown = np.full((height, width, 3), 255, np.uint8)
    shown[: new.shape[0], : new.shape[1]] = 170 + new // 3
    shown[changed] = (230, 0, 0)
    return shown


def _changed(approved: np.ndarray, new: np.ndarray) -> np.ndarray:
    return np.abs(approved.astype(np.int16) - new).max(axis=2) > LEVEL
