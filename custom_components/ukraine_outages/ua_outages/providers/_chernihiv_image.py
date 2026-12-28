"""Reading Chernihivoblenergo's schedule picture, as Telegram shows it: a 471×800 JPEG.

A header («28.12.2026», with «ОНОВЛЕНИЙ» in red beside a changed one) and twelve peach tiles,
1.1–6.2, each with its label and either up to four lines «⚡ 07:00 - 12:00» or «ВІДКЛЮЧЕНЬ НЕ
ПРОГНОЗУЄТЬСЯ». The digits are about 8×15 px, blurred by JPEG and touch each other, so a line
is not cut into glyphs. It is matched as a whole: the font is known, so each symbol's place
follows from the ones before it, and at every place the symbols that may stand there are compared
with templates, a quarter of a pixel at a time. The templates (``TILE_DIGITS``, ``HEADER_DIGITS``)
are medians of the glyphs of the channel's 66 pictures from 02.11 to 28.12.2026: templates cut from
two or three pictures confuse 6 with 8. These read all 744 tiles of the 62 pictures with today's
header right (the first four, with a thinner date, are refused), templates of November's pictures
read all of December's, and pictures made worse (blur, JPEG quality 50) give unknown queues, not
wrong hours.

A queue's hours are used only if every symbol matches closely, no other reading comes near, the
times make sense and follow each other, and the tile's label is that queue's; otherwise the queue
is unknown. The date in the header must be the post's day, or the picture is refused.
"""

from __future__ import annotations

import base64
import re
import zlib
from collections.abc import Mapping, Sequence
from datetime import date
from functools import cache
from operator import mul
from typing import NamedTuple

from PIL import Image, ImageChops

from ._image import decode_jpeg, runs
from .base import fail

GROUPS = tuple(f"{q}.{s}" for q in range(1, 7) for s in (1, 2))
SIZE = (range(470, 473), range(799, 802))
NO_OUTAGES = ("ВІДКЛЮЧЕНЬ", "НЕ", "ПРОГНОЗУЄТЬСЯ")

#: The tiles' colour (255, 199, 156), give or take JPEG.
PEACH = ((236, 255), (181, 221), (126, 179))
TILE_SIDE = range(120, 145)
#: Where a tile's text is, from its corner: below the label; the times are right of the lightning.
TEXT_TOP, TEXT_BOTTOM = 33, 130
TIMES_LEFT, TIMES_RIGHT = 34, 129
LINE_HEIGHT = range(12, 20)

#: Horizontal steps per pixel when a symbol is placed.
STEPS = 4
#: How far a symbol may be from where the ones before it put it, in steps.
SLACK = 3
#: Readings of a line kept while it is matched.
BEAM = 6
#: Mean squared difference (0–1) of a symbol from its template: under 0.035 on real pictures;
#: text that is not a time has a symbol at 0.27 or more.
MATCH = 0.05
#: The next best reading of a line must be worse by this much in total (over 0.004 on real pictures).
MARGIN = 0.003
#: The same for a label or a word, scaled to the template's size (real: 0.055 and less; between
#: words 0.19 and more; labels are told by the nearest one).
THUMB_MATCH = 0.08

HOUR = ("012", "0123456789", ":", "012345", "05")
TIMES = (*HOUR, "-", *HOUR)
DATE = ("0123", "0123456789", ".", "01", "0123456789", ".", "2", "0", "23", "0123456789")

_SQUARES = tuple(v * v for v in range(256))


class Font(NamedTuple):
    """Templates (ink 0–255, one row a pixel, ``STEPS`` columns a pixel) and the steps to the next symbol."""

    height: int
    glyphs: Mapping[str, Image.Image]
    advance: Mapping[str, int]


#: (symbol, width in pixels, steps to the next symbol); the pixels follow in ``*_PIXELS``.
TILE_HEIGHT = 20
TILE_DIGITS = (
    ("0", 8, 34),
    ("1", 5, 22),
    ("2", 8, 34),
    ("3", 8, 33),
    ("4", 8, 34),
    ("5", 8, 33),
    ("6", 8, 34),
    ("7", 7, 30),
    ("8", 8, 34),
    ("9", 8, 34),
    (":", 3, 15),
    ("-", 14, 56),
)
TILE_PIXELS = (
    "eNrFlAGNJCEQRbGABSxgAQtYKAtYwAIWsIAFLJQFLLCv6J7dzV12+nLJ5SqZrpkBuj7//yrnfgmfcg7OhTpVR3Zl7bX2CH2rtLXy2MPnteRvc9"
    "8zFd7DR3XPGDsFtHgXpZbs3btIElwcmqUvzXNtzXXy8IWHe3qs1zfOulRL5Ko/lfMxJ1s3Dqa4rMbBjBWgxkGDD+EuVZsn5xAD/ExOONHdeGua"
    "XNMBFtbgErzCv1lXtZK8R0IIrnHzOUds20JzbhY1AMziZyLQKJlGTdEocSVi9zD2hF+NYzXPNVOW5KkFkARRnfc2yBa7mC72OB+S4S7t0ALo6x"
    "xagUm575qmPS8EKediqSW91+iOQG13+LA6zve9+2HgZG83JlPx5HLw+zDWULLAM3g51JPhnns0vCJHBg6MORVEDQ5ZH8Y7d7c6zku9TPSOviAW"
    "2QOO4P5731lLSvH4CXnMNGMO8fXog/579WG6rxHwckkFJ+kq0ou3jC9Orohv/uAzwZ1Cuz0epPwRf9aDL/9R/9N/4KvHfzPEPjLaZakJnqij1U"
    "hmn6Lp8an1WkjgPPngu36j7QsfPagRf2K/avgeexBJL/YOd6tT2OZDTMmsz7IRY9DXSkf3CZFxHnXkWrLyiIBytqSvJbmW4hFzmGlKzU9Snl7N"
    "0d+9WvDO4QCOtBT6zQBY+XblitWajY9o1gMB3NocSnAr7C/3/nMunHP0kZ5z7KPXjSusd7hiHj1rGc88vbV0F75p/XXm6a2R/J7VZiReW+Z1oQ"
    "f5ssSnIva/9OptX7vnqdzz9NLy9trdCg8Ag8+92Vjs7TvXPgSZw+ZBLQ8a/MOwVvhqmWwip89fEKLpa+QQ/wXmBxWWvbQ="
)
HEADER_HEIGHT = 28
HEADER_DIGITS = (
    ("0", 15, 63),
    ("1", 9, 38),
    ("2", 15, 62),
    ("3", 15, 61),
    ("4", 15, 62),
    ("5", 15, 62),
    ("6", 15, 65),
    ("7", 14, 56),
    ("8", 16, 64),
    ("9", 15, 63),
    (".", 6, 26),
)
HEADER_PIXELS = (
    "eNq9V12B7ioMxAIWsIAFLGABC1jAAhawgAUsYAELvZBJKOzZv3Mebh52O/1aCElmkir1h7mYck7RETCpP2Q9GqVsfbYVo/NzWLb0ZEuZ/nc/5t"
    "8RlAoPXdBNO5cfG7a1ZL/hZ7/6f4Pjb+CXS/UPcB8Bf5PWCfcbnbOUQYuoON7YzDDoF4+oZ2R9aX2M3opH2LX13jur1femQ0r0RpjrVW1cXL7V"
    "VGn7p3K6jotcG21djbGFLubb+euL9PXFbx7Of7PFvhP7tLzO56aZ7yLA9WlRn3HX54wczocgZ6Ou+oymIxwZ0aD0dadQxSjXlfqAClx/q2bY/X"
    "q3aPa8GR9CmATRxIcsnuFVxwgFUTihjh5t8Fp5cMSdaHHlT8RlxchgFS4ZeCOrKEOPxh0nMMvANB3w6RUWwziDUz5AV/thSVtr3TajfjIT8rQU"
    "zHF0ivk+nuTM9mPb4SI4lECiSKnJmnUnFT4fUpZja616qSJyctEHvyIMxtoA7lIsC1OhkGOOz1ztGy/x8oWTN8S7mfJypkKSkRZv/d43pTFZHc"
    "SrTO+E7bP4pssL5/6OUpeQhZbB5aDLEZxZm4f8kpM21b52q5nLyrilIT/nZ5dImhb0VT+7fsGebtUZDoFMLYYo0vkuoEgdoPwI+J6J4FsNBMHF"
    "wZD27IUhvTmCkAwMNZ5hRZxpvQk7EgdoFQUwBFA/ubPWn9Gfby3DWF+zyPDYZbVJu0On/HijQQyYLKob6kUm+2N2bHot3t12+Ks2ujP1gla0bl"
    "k0FiK23TkzybA554N3muFY/WP0YpW/hEFfcATA0TrLCOTJeopWJTqXVRG4PwnbFjHRZxdhjd7QSO0ChlXZSfH80KIorX9h2b8GFkLUGrT96RlB"
    "yTod6jYlGB0byNGQAx617F4euZ97Madp9aPMNNJBqDBDp86Np2hfItuQMhG7AYJNZaKmMki2SMUo7+BJwHYpAnplQ/AynzwlTXUbNXwQ1XjBmX"
    "fAhglhcKk4gzWt7IveZkQ9UW/2Mxi+gOaTpVb4sRHXcy1wQ2+ZYM13L86rKmxuELvEabG/E7t02lW9T/0OMe3hXrl6ehLinBqgkwyPfz7ox9Gn"
    "8aDMBdxEzhU3UcGa68F8CUw454BqPhsDrq2x4n6wnCvu5L2jjEwrWHE/uMRsjyA0r9nfNhztEykSv+2KdIpo7tHgmfS567bA+TnqQoq7zTJR8R"
    "dGkUzhKPEDDoiS3nnDPB+tw0IGVTsa2mA6OhfGyRMvol6aO1Po8WCIGNJMkvTxfvmDPzv8pt/+M863v/C/z4EuoQUEeFYrpgZjrg4RJcGAxJot"
    "dEWaPiaGXyrdSt8xe9s8RNqWk+3c7GLzbNrwlL8NSxSqICX7cwDafsP+S4gWECVmEcGCxMbU4OdF8XYnsEl+B3/BzQZcSskxSbdy1B/D3cvC3Y"
    "/i3Y9oh+p5rtv96GrW6kgccV9HSZP/lyz9fwby+/WNUI5G3Fxbd2jMYa35D4PJKas="
)
#: Thumbnails of the twelve labels and of the three words of ``NO_OUTAGES``.
LABEL_SIZE, WORD_SIZE = (24, 14), (48, 12)
LABEL_PIXELS = (
    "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"
    "Y/+Jr5P5LmKA4="
)
WORD_PIXELS = (
    "eNp9lQ2RBCkMhbGABSxgAQuxgAUsxEIsxEIsxEIsxAL3oHt29/a2jqqpaXo+Hu+Fn1HjNrRWNTwoNaHCZkLaSWfTRUr4iWR1HTpLydhrZmsZKT"
    "3n2lQ802bOzFzJCw9hlEI5coFfLpcXB0/stYaIz+Sk0IeftX3z0/XybJe3UoMvH83t4Xv5wXvOb95jlVffwWsIg7dZ0zhH+Gq5N33z6Lz83uBF"
    "M2Lm9oPFiL0l2e3y6/Bi+vGjh+8YMHP1mi7Qx/gkxZvWczz+Hfz8+JdSVrz+B/xPzpx2eE64RT3BjzPqqQ8//PjKC/089efcsYMQfbNnO/oUmB"
    "v8WQiMuXymMq/WMUJYoTvqojUKrb7aYOBlcGfmsajhHdhyW9daur2d/23qEWE8Ryt1iMfpYgVb7UvtdH40N12Gyu7QdXiUam/001eHHYvzG9yH"
    "v+2bn7/41oZcPo/W6E9rrX7x9fCnc/jZPvoZMn76/9av7eqfdvU/vDGNcaaA+ssnHJoh3qtv3/o3wR2HKvQP/9X+o3/yvlmZ2seP8aJBT/jffi"
    "DbYOW0L/8ye33r8y8/efPWP/P+xd+8a5wJWr/T/LVef/p/IkyNuCU7frAf7g44+wGbUH7vhzCZjs3qQdW0aTpDoJnV4WtYQRFiEm6Xc/HMmPh4"
    "WK6A/3NwnEWmLTxi1uHN8O1QZMPFgK3YsEBBvpwdBxeHqizwguvNlhNGEOg+vYBvsNGdj87CW0GzURgGdYna9OHnM6yRF12lAzwCL68ifHhdrn"
    "BFM5opDEyq0FeuLfpovh59NcizD5xWhGNhHKPC6RVnuRx+G8XdDHn42MeOHH4fXsFHpa3Vo18+gx0LZPvhrX9446MvKGTvm6uTVDp5VX3IV95W"
    "Xj9PXvw4Y7ScBRFPXpuiyHrz0uXxH/Hhbz0F8XBPodK3PrhcXVBi+uhjFenl57kjE/VBVtv++E+yjZXEX8IQbIFy98Mok+mzHyqqVDB5ISkcgm"
    "E0pds/dt/Nww=="
)


def _unpack(data: str) -> bytes:
    return zlib.decompress(base64.b64decode(data))


def _font(symbols: Sequence[tuple[str, int, int]], height: int, data: str) -> Font:
    pixels, glyphs, at = _unpack(data), {}, 0
    for symbol, width, _ in symbols:
        glyph = Image.frombytes("L", (width, height), pixels[at : at + width * height])
        glyphs[symbol] = glyph.resize((width * STEPS, height), Image.Resampling.BICUBIC)
        at += width * height
    return Font(height, glyphs, {symbol: advance for symbol, _, advance in symbols})


def _thumbs(names: Sequence[str], size: tuple[int, int], data: str) -> dict[str, Image.Image]:
    pixels, area = _unpack(data), size[0] * size[1]
    return {name: Image.frombytes("L", size, pixels[i * area : (i + 1) * area]) for i, name in enumerate(names)}


@cache
def _tile_font() -> Font:
    return _font(TILE_DIGITS, TILE_HEIGHT, TILE_PIXELS)


@cache
def _header_font() -> Font:
    return _font(HEADER_DIGITS, HEADER_HEIGHT, HEADER_PIXELS)


@cache
def _labels() -> dict[str, Image.Image]:
    return _thumbs(GROUPS, LABEL_SIZE, LABEL_PIXELS)


@cache
def _words() -> dict[str, Image.Image]:
    return _thumbs(NO_OUTAGES, WORD_SIZE, WORD_PIXELS)


def _ramp(empty: int, full: int) -> list[int]:
    """A lookup table from ``empty`` (0) to ``full`` (255) and flat outside."""
    return [min(255, max(0, round((v - empty) * 255 / (full - empty)))) for v in range(256)]


_TILE_INK = _ramp(206, 0)
_HEADER_INK = _ramp(230, 30)
_LABEL_INK = _ramp(150, 255)
_HALF = [255 * (v > 127) for v in range(256)]


def _difference(a: Image.Image, b: Image.Image) -> float:
    """Mean squared difference of two images of the same size, 0–1."""
    histogram = ImageChops.difference(a, b).histogram()
    return sum(map(mul, histogram, _SQUARES)) / (a.width * a.height * 65025)


def _shares(mask: Image.Image, *, rows: bool) -> bytes:
    """How much of each row (or column) is set, 0–255."""
    return mask.resize((1, mask.height) if rows else (mask.width, 1), Image.Resampling.BOX).tobytes()


def read_line(
    ink: Image.Image, left: float, width: int, centre: float, font: Font, pattern: Sequence[str]
) -> str | None:
    """The text of ``pattern`` (the symbols possible at each place) on the line, or ``None``.

    ``left`` and ``width`` bound the text; it may start anywhere in the first quarter of them.
    """

    def sample(shift: float) -> Image.Image:
        top = centre - font.height / 2 + shift
        box = (left, top, left + width, top + font.height)
        return ink.resize((width * STEPS, font.height), Image.Resampling.BICUBIC, box=box)

    def compare(line: Image.Image, symbol: str, x: int) -> float:
        glyph = font.glyphs[symbol]
        if x < 0 or x + glyph.width > line.width:
            return 1.0
        return _difference(line.crop((x, 0, x + glyph.width, font.height)), glyph)

    # The line's height is known to half a pixel and its start is not: the first symbol tells both.
    places = range(0, width * STEPS // 4, 2)
    options = []
    for shift in (0.0, -0.25, 0.25, -0.5, 0.5):
        line = sample(shift)
        options.append((min((compare(line, s, x), x) for s in pattern[0] for x in places), shift))
    line = sample(min(options)[1])
    starts: list[int] = []
    for _, x in sorted((min(compare(line, s, x) for s in pattern[0]), x) for x in places):
        if all(abs(x - other) > SLACK for other in starts):
            starts.append(x)
        if len(starts) == 3:
            break

    known: dict[tuple[str, int], float] = {}

    def cost(symbol: str, x: int) -> float:
        if (symbol, x) not in known:
            known[symbol, x] = compare(line, symbol, x)
        return known[symbol, x]

    found: dict[str, tuple[float, float]] = {}
    for start in starts:
        # (total cost, the worst symbol's, where the next symbol is, text)
        readings = [(0.0, 0.0, start, "")]
        for symbols in pattern:
            longer = []
            for total, worst, x, text in readings:
                for symbol in symbols:
                    at_x, place = min((cost(symbol, x + d), x + d) for d in range(-SLACK, SLACK + 1))
                    longer.append((total + at_x, max(worst, at_x), place + font.advance[symbol], text + symbol))
            readings = sorted(longer)[:BEAM]
        for total, worst, _, text in readings:
            if text not in found or total < found[text][0]:
                found[text] = (total, worst)
    (text, (total, worst)), (_, (second, _)) = sorted(found.items(), key=lambda item: item[1])[:2]
    return text if worst <= MATCH and second - total >= MARGIN else None


def find_tiles(image: Image.Image) -> list[tuple[int, int]]:
    """The top left corners of the twelve tiles, in the order of ``GROUPS``."""
    masks = [
        band.point([255 * (low <= v <= high) for v in range(256)])
        for band, (low, high) in zip(image.split(), PEACH, strict=True)
    ]
    mask = ImageChops.darker(ImageChops.darker(masks[0], masks[1]), masks[2])
    rows = [r for r in runs([v > 13 for v in _shares(mask, rows=True)]) if r[1] - r[0] >= 20]
    columns = [r for r in runs([v > 25 for v in _shares(mask, rows=False)]) if r[1] - r[0] >= 20]
    if len(rows) != 4 or len(columns) != 3 or any(b - a not in TILE_SIDE for a, b in rows + columns):
        fail(f"Chernihiv: no four rows of three tiles in the picture ({rows}, {columns})")
    return [(x, y) for y, _ in rows for x, _ in columns]


def header_day(image: Image.Image) -> date:
    # «ОНОВЛЕНИЙ» beside the date is red: in the red channel it is as light as the page.
    ink = image.getchannel(0).point(_HEADER_INK)
    area = ink.crop((150, 42, 322, 84)).point(_HALF)
    lines = [r for r in runs([v >= 12 for v in _shares(area, rows=True)]) if r[1] - r[0] >= 10]
    text = None
    if len(lines) == 1:
        text = read_line(ink, 172, 146, 42 + sum(lines[0]) / 2, _header_font(), DATE)
    if text is None:
        fail("Chernihiv: the picture's date is not readable")
    try:
        return date(int(text[6:]), int(text[3:5]), int(text[:2]))
    except ValueError:
        fail(f"Chernihiv: the picture has an impossible date ({text})")


def _label(image: Image.Image, x: int, y: int) -> str | None:
    """Which label the tile's is most like."""
    red, green, blue = image.crop((x + 20, y + 2, x + 112, y + 36)).split()
    white = ImageChops.darker(ImageChops.darker(red, green), blue)
    box = white.point([255 * (v > 225) for v in range(256)]).getbbox()
    if box is None:
        return None
    seen = white.point(_LABEL_INK).resize(LABEL_SIZE, Image.Resampling.BICUBIC, box=box)
    distance, label = min((_difference(seen, thumb), label) for label, thumb in _labels().items())
    return label if distance <= THUMB_MATCH else None


def _says_no_outages(ink: Image.Image, x: int, lines: list[tuple[int, int]]) -> bool:
    if len(lines) != len(NO_OUTAGES):
        return False
    for (top, bottom), thumb in zip(lines, _words().values(), strict=True):
        strip = ink.crop((x + 3, top, x + TIMES_RIGHT, bottom))
        box = strip.point(_HALF).getbbox()
        if box is None:
            return False
        seen = strip.resize(WORD_SIZE, Image.Resampling.BICUBIC, box=(box[0], 0, box[2], strip.height))
        if _difference(seen, thumb) > THUMB_MATCH:
            return False
    return True


def _read_tile(image: Image.Image, ink: Image.Image, x: int, y: int, group: str) -> list[tuple[int, int]] | None:
    """The outages of a tile in minutes of the day; ``None`` if anything about it is in doubt."""
    if _label(image, x, y) != group:
        return None
    text = ink.crop((x + TIMES_LEFT, y + TEXT_TOP, x + TIMES_RIGHT, y + TEXT_BOTTOM)).point(_HALF)
    lines = [(y + TEXT_TOP + a, y + TEXT_TOP + b) for a, b in runs([v >= 16 for v in _shares(text, rows=True)])]
    if not lines or any(b - a not in LINE_HEIGHT for a, b in lines):
        return None
    if _says_no_outages(ink, x, lines):
        return []
    outages: list[tuple[int, int]] = []
    for top, bottom in lines:
        times = read_line(ink, x + 18, 112, (top + bottom) / 2, _tile_font(), TIMES)
        if times is None:
            return None
        h1, m1, h2, m2 = (int(v) for v in re.split("[:-]", times))
        start, end = h1 * 60 + m1, (h2 * 60 + m2) or 24 * 60
        if h1 > 23 or not start < end <= 24 * 60 or (outages and start < outages[-1][1]):
            return None
        outages.append((start, end))
    return outages


def parse_image(jpeg: bytes, day: date) -> dict[str, list[tuple[int, int]] | None]:
    """Every queue's outages in minutes of ``day``; ``None`` for a queue that could not be read."""
    image = decode_jpeg(jpeg, SIZE, "Chernihiv")
    if (shown := header_day(image)) != day:
        fail(f"Chernihiv: the picture is for {shown:%d.%m.%Y}, the post for {day:%d.%m.%Y}")
    ink = image.convert("L").point(_TILE_INK)
    return {
        group: _read_tile(image, ink, x, y, group)
        for group, (x, y) in zip(GROUPS, find_tiles(image), strict=True)
    }
