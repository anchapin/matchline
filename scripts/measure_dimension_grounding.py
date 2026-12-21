#!/usr/bin/env python3
"""Phase 0 measurement for #1459 (DraftForge-mined dimension-grounded bench).

Measures, per sheet, how well the values the extraction path produces trace
back to values that are actually printed on that sheet:

* traced share  -- extracted values that match a printed value on the sheet
                   (untraced values are the hallucination bucket);
* dropped share -- printed values (dimension callouts in particular) that
                   never make it into the extraction output;
* clean/dirty   -- the same measurement on a raster-degraded copy of the
                   sheet, produced programmatically from the clean sheet.

This is a measurement only: nothing here is wired into the regular bench or
into the production pipeline, and no dataset paths or machine paths appear in
the code.

OCR engine note: the production text reader (``room_labels.detect_text``)
needs ``rapidocr_onnxruntime``, which is not installable in this offline
environment. When the engine is missing the script falls back to a
deterministic glyph-template reader that produces ``room_labels.TextBox``
objects, so the *production* parsing/assignment functions
(``looks_like_dimension``, ``parse_room_label``, ``label_spaces_from_sheet``)
can still be measured. The fallback is labelled as such in the output.

    uv run --no-sync python scripts/measure_dimension_grounding.py
"""

from __future__ import annotations

import argparse
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import ndimage

from room_labels import (
    LabeledSpace,
    TextBox,
    label_spaces_from_sheet,
    looks_like_dimension,
)

# ---------------------------------------------------------------------------
# Fixture families
# ---------------------------------------------------------------------------
#
# The repo ships no committed rendered-plan fixture set (there is no
# tests/fixtures/plan_recipe/**.plan.pdf), so the sheets are generated here,
# deterministically, from the same drawing primitives the repo uses elsewhere
# (PIL + DejaVu, like ``room_labels.synthesize_test_plan``). Every printed
# string is recorded at generation time, which is what makes the printed-value
# ground truth exact.

FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
)

PLAN_W, PLAN_H = 1400, 900
TITLE_SIZE = 26
LABEL_SIZE = 30
SMALL_SIZE = 22

# DraftForge-style explicit dimension callouts (single mechanical part).
PART_DIMS = [
    "120.00",
    "45.50",
    "R 8.00",
    "DIA 10.00",
    "2X DIA 6.00",
    "M8 X 1.25",
    "30 DEG",
    "16.00",
]

# Architectural dimension strings (the way a plan sheet carries dimensions).
PLAN_DIMS = [
    "17'-6\"",
    "12' 4\"",
    "@ 16 O.C.",
    '1/2"',
    "5 X 5",
]

CHARSET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-'\"@:/="
TEMPLATE_SIZES = (SMALL_SIZE, TITLE_SIZE, LABEL_SIZE)


def load_font(size: int):
    """Font for the generated sheets; mirrors ``synth.symbols._render_font``."""
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


@dataclass
class Printed:
    """One value printed on the sheet."""

    text: str
    kind: str  # "dim" | "label" | "other"


@dataclass
class Sheet:
    """A generated sheet: the pixels plus the exact printed ground truth."""

    name: str
    family: str
    image: np.ndarray  # (H, W) float64, 0 = ink, 255 = paper
    printed: list[Printed]
    spaces: list[LabeledSpace] = field(default_factory=list)
    expected: dict = field(default_factory=dict)  # space index -> (name, number)


def _draw_text(d, xy, text, size, kind, printed, anchor="lt"):
    """Draw `text` and record it as a printed value."""
    font = load_font(size)
    d.text(xy, text, fill=0, font=font, anchor=anchor)
    printed.append(Printed(text=text, kind=kind))


def build_part_sheet(seed: int) -> Sheet:
    """A DraftForge-style mechanical part: one outline, explicit callouts."""
    rng = np.random.default_rng(seed)
    img = Image.new("L", (PLAN_W, PLAN_H), 255)
    d = ImageDraw.Draw(img)
    printed: list[Printed] = []

    ox, oy = 220, 220
    ow, oh = 620, 320
    d.rectangle([ox, oy, ox + ow, oy + oh], outline=0, width=3)
    # a step in the outline so the part is not a plain rectangle
    d.rectangle([ox + ow, oy + 120, ox + ow + 120, oy + 240], outline=0, width=3)

    # holes with their own callouts
    for i in range(4):
        hx = ox + 100 + i * 170
        hy = oy + oh + 150
        r = 26
        d.ellipse([hx - r, hy - r, hx + r, hy + r], outline=0, width=3)
        _draw_text(
            d,
            (hx - 40, hy + r + 12),
            PART_DIMS[(seed + i) % len(PART_DIMS)],
            SMALL_SIZE,
            "dim",
            printed,
        )

    # linear dimension callouts with witness/dimension lines
    for i in range(4):
        x0 = ox + 40 + i * 200
        y = oy - 60
        d.line([x0, oy, x0, y], fill=0, width=1)
        d.line([x0, y, x0 + 120, y], fill=0, width=1)
        _draw_text(
            d,
            (x0 + 60, y - 34),
            PART_DIMS[(seed + 4 + i) % len(PART_DIMS)],
            SMALL_SIZE,
            "dim",
            printed,
        )

    # title block
    d.rectangle([PLAN_W - 420, PLAN_H - 190, PLAN_W - 60, PLAN_H - 60], outline=0, width=2)
    _draw_text(d, (PLAN_W - 400, PLAN_H - 170), f"PART A-{17 + seed}", SMALL_SIZE, "other", printed)
    _draw_text(d, (PLAN_W - 400, PLAN_H - 130), "REV B", SMALL_SIZE, "other", printed)
    _draw_text(d, (PLAN_W - 400, PLAN_H - 90), "SCALE 1:1", SMALL_SIZE, "other", printed)

    _draw_text(d, (60, 60), f"PART SHEET {seed:03d}", TITLE_SIZE, "other", printed)
    # a label-shaped string, so the label side of the score is not empty
    _draw_text(d, (60, 120), "DATUM A", SMALL_SIZE, "label", printed)
    _draw_text(d, (60, PLAN_H - 60), f"RUN {rng.integers(100, 999)}", SMALL_SIZE, "other", printed)

    arr = np.asarray(img).astype(np.float64)
    return Sheet(name=f"part_{seed:03d}", family="part", image=arr, printed=printed)


def build_plan_sheet(seed: int) -> Sheet:
    """An architectural plan sheet: room labels + margin dimension strings."""
    img = Image.new("L", (PLAN_W, PLAN_H), 255)
    d = ImageDraw.Draw(img)
    printed: list[Printed] = []

    rooms = [
        (80, 140, 460, 300, "OPEN OFFICE", "201"),
        (560, 140, 340, 300, "CONF", "202"),
        (920, 140, 380, 300, "LOBBY", "100"),
        (80, 460, 380, 320, "RESTROOM", "205A"),
        (480, 460, 340, 320, "STORAGE", "208"),
        (840, 460, 460, 320, "MECH", "209"),
    ]
    spaces: list[LabeledSpace] = []
    expected: dict = {}
    for i, (x, y, w, h, name, number) in enumerate(rooms):
        d.rectangle([x, y, x + w, y + h], outline=0, width=8, fill=255)
        poly = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
        spaces.append(LabeledSpace(polygon_px=poly, source=f"gen:room{i}"))
        label = f"{name} {number}"
        bb = d.textbbox((0, 0), label, font=load_font(LABEL_SIZE))
        d.text(
            (x + w / 2 - (bb[2] - bb[0]) / 2, y + h / 2 - (bb[3] - bb[1]) / 2),
            label,
            fill=0,
            font=load_font(LABEL_SIZE),
        )
        printed.append(Printed(text=label, kind="label"))
        expected[i] = (name, number)

    # dimension strings live in the margin, the way a plan sheet carries them
    for i, dim in enumerate(PLAN_DIMS):
        x = 120 + i * 250
        d.line([x, 100, x + 190, 100], fill=0, width=1)
        _draw_text(d, (x + 95, 60), dim, SMALL_SIZE, "dim", printed)

    # a notes block with dimension-looking text (notes are NOT callouts)
    d.rectangle([80, PLAN_H - 150, 620, PLAN_H - 60], outline=0, width=2)
    _draw_text(d, (100, PLAN_H - 135), "NOTES", SMALL_SIZE, "other", printed)
    _draw_text(d, (100, PLAN_H - 100), '1/2" = 1\'-0"', SMALL_SIZE, "other", printed)

    _draw_text(
        d, (PLAN_W - 520, PLAN_H - 120), f"A-{101 + seed} LEVEL 1", TITLE_SIZE, "other", printed
    )

    arr = np.asarray(img).astype(np.float64)
    return Sheet(
        name=f"plan_{seed:03d}",
        family="plan",
        image=arr,
        printed=printed,
        spaces=spaces,
        expected=expected,
    )


def build_prod_plan_sheet() -> Sheet:
    """The repo's own rendered plan fixture: ``room_labels.synthesize_test_plan``.

    Printed ground truth is reconstructed from the function's ``expected`` map
    (room index -> (name, number)); the stray "NOTE 1" printed outside every
    room is added as a printed non-room label (it is drawn by the fixture, see
    room_labels.py).
    """
    from room_labels import synthesize_test_plan

    arr, spaces, expected = synthesize_test_plan()
    printed: list[Printed] = []
    for name, number in expected.values():
        printed.append(Printed(text=f"{name} {number}".strip(), kind="label"))
    printed.append(Printed(text="NOTE 1", kind="other"))
    return Sheet(
        name="prod_plan_000",
        family="prod_plan",
        image=arr,
        printed=printed,
        spaces=list(spaces),
        expected=dict(expected),
    )


def build_sheets(seeds: int) -> list[Sheet]:
    sheets = [build_part_sheet(s) for s in range(seeds)]
    sheets += [build_plan_sheet(s) for s in range(seeds)]
    sheets.append(build_prod_plan_sheet())
    return sheets


# ---------------------------------------------------------------------------
# Degradation (the "dirty" copy of a clean sheet)
# ---------------------------------------------------------------------------


def degrade(gray: np.ndarray, seed: int) -> np.ndarray:
    """Raster-degrade a clean sheet: resample, blur, fade, noise, quantize."""
    rng = np.random.default_rng(1000 + seed)
    img = Image.fromarray(gray.astype(np.uint8), mode="L")
    w, h = img.size
    small = img.resize((max(1, int(w * 0.55)), max(1, int(h * 0.55))), Image.BILINEAR)
    img = small.resize((w, h), Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(radius=1.1))
    arr = np.asarray(img).astype(np.float64)
    arr = 0.62 * arr + 0.38 * 120.0  # faded print
    arr = arr + rng.normal(0.0, 9.0, arr.shape)  # sensor noise
    arr = np.round(arr / 16.0) * 16.0  # 16-level quantization (scan-like)
    arr = np.clip(arr, 0.0, 255.0)
    return arr


# ---------------------------------------------------------------------------
# Fallback text reader (used when the OCR engine is unavailable)
# ---------------------------------------------------------------------------


GRID = 20


def _ink_map(patch: np.ndarray) -> np.ndarray:
    """Ink strength of a grayscale patch, resampled to a GRID x GRID map."""
    ink = np.clip(patch.max() - patch, 0.0, None)
    im = Image.fromarray(ink.astype(np.float32), mode="F").resize((GRID, GRID), Image.BILINEAR)
    return np.asarray(im, dtype=np.float64)


def _binary_shape(patch: np.ndarray) -> np.ndarray:
    """Binarized glyph shape resampled onto a GRID x GRID grid."""
    thr = 0.5 * (float(patch.max()) + float(patch.min()))
    mask = patch < thr
    ys = np.minimum((np.arange(GRID) * mask.shape[0]) // GRID, mask.shape[0] - 1)
    xs = np.minimum((np.arange(GRID) * mask.shape[1]) // GRID, mask.shape[1] - 1)
    return mask[np.ix_(ys, xs)]


def _unit(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-9 else vec


def _glyph_patch(ch: str, size: int) -> np.ndarray | None:
    """Grayscale patch of one rendered glyph, cropped to its ink."""
    font = load_font(size)
    img = Image.new("L", (size * 3, size * 3), 255)
    ImageDraw.Draw(img).text((size, size), ch, fill=0, font=font)
    arr = np.asarray(img).astype(np.float64)
    ys, xs = np.nonzero(arr < 200)
    if len(xs) == 0:
        return None
    return arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def _templates() -> list[tuple[str, np.ndarray, np.ndarray, float]]:
    out = []
    for size in TEMPLATE_SIZES:
        for ch in CHARSET:
            patch = _glyph_patch(ch, size)
            if patch is None:
                continue
            out.append(
                (
                    ch,
                    _unit(_ink_map(patch)),
                    _binary_shape(patch),
                    patch.shape[1] / patch.shape[0],
                )
            )
    return out


_TEMPLATES = None


def templates() -> list[tuple[str, np.ndarray, float]]:
    global _TEMPLATES
    if _TEMPLATES is None:
        _TEMPLATES = _templates()
    return _TEMPLATES


def _otsu(gray: np.ndarray) -> int:
    hist = np.bincount(gray.ravel().astype(np.int64), minlength=256).astype(np.float64)
    total = gray.size
    sum_all = float(np.dot(np.arange(256), hist))
    w_b = 0.0
    sum_b = 0.0
    best_var = -1.0
    thr = 128
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        var = w_b * w_f * ((sum_b / w_b) - ((sum_all - sum_b) / w_f)) ** 2
        if var > best_var:
            best_var = var
            thr = t
    return thr


def _split_columns(mask: np.ndarray) -> list[np.ndarray]:
    """Split a connected blob at blank columns (splits touching glyph pairs)."""
    cols = mask.any(axis=0)
    runs = []
    start = None
    for i, v in enumerate(cols):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(cols)))
    if len(runs) <= 1:
        return [mask]
    return [mask[:, a:b] for a, b in runs]


def _classify(patch: np.ndarray) -> tuple[str, float]:
    """Match a grayscale glyph patch against the rendered glyph templates."""
    vec = _unit(_ink_map(patch))
    shape = _binary_shape(patch)
    ar = patch.shape[1] / patch.shape[0]
    best_ch, best_score = "", -1.0
    for ch, tvec, tshape, tar in templates():
        inter = float(np.logical_and(shape, tshape).sum())
        union = float(np.logical_or(shape, tshape).sum())
        iou = inter / union if union else 0.0
        cos = float(np.sum(vec * tvec))
        score = 0.55 * cos + 0.45 * iou - 0.15 * abs(math.log((ar + 0.05) / (tar + 0.05)))
        if score > best_score:
            best_ch, best_score = ch, score
    return best_ch, best_score


def _glyph_metrics() -> dict[str, tuple[float, float, float]]:
    """Per-character advance and ink bearings, as fractions of the font size."""
    size = 100
    font = load_font(size)
    out: dict[str, tuple[float, float, float]] = {}
    for ch in CHARSET:
        img = Image.new("L", (size * 3, size * 3), 255)
        ImageDraw.Draw(img).text((size, size), ch, fill=0, font=font)
        arr = np.asarray(img).astype(np.float64)
        ys, xs = np.nonzero(arr < 200)
        if len(xs) == 0:
            continue
        adv = float(font.getlength(ch)) / size
        left = (float(xs.min()) - size) / size
        right = (float(xs.max()) + 1 - size) / size
        out[ch] = (adv, left, right)
    return out


_METRICS = None
_SPACE_FRAC = 0.318


def metrics() -> dict[str, tuple[float, float, float]]:
    global _METRICS
    if _METRICS is None:
        _METRICS = _glyph_metrics()
    return _METRICS


def _v_overlap(a, b) -> float:
    ov = min(a[3], b[3]) - max(a[1], b[1])
    if ov <= 0:
        return 0.0
    return ov / max(1.0, min(a[3] - a[1], b[3] - b[1]))


def _expected_gap(prev_ch: str, next_ch: str, size_est: float) -> float:
    """Ink gap the font itself puts between two glyphs (no space printed)."""
    met = metrics()
    if prev_ch not in met or next_ch not in met:
        return 0.0
    adv, _left, right = met[prev_ch]
    _adv2, left2, _right2 = met[next_ch]
    return size_est * ((adv - right) + left2)


def _merge_stacked_dots(glyphs: list[TextBox]) -> list[TextBox]:
    """Merge the two dots of a colon into one ':' glyph."""
    consumed: set[int] = set()
    merged: dict[int, TextBox] = {}
    for i, a in enumerate(glyphs):
        if a.text != "." or i in consumed:
            continue
        for j in range(i + 1, len(glyphs)):
            b = glyphs[j]
            if j in consumed or b.text != ".":
                continue
            if a.bbox[0] <= b.bbox[2] and b.bbox[0] <= a.bbox[2]:
                if 0 < b.bbox[1] - a.bbox[3] <= 8.0:
                    consumed.add(i)
                    consumed.add(j)
                    merged[i] = TextBox(
                        text=":",
                        bbox=(
                            min(a.bbox[0], b.bbox[0]),
                            min(a.bbox[1], b.bbox[1]),
                            max(a.bbox[2], b.bbox[2]),
                            max(a.bbox[3], b.bbox[3]),
                        ),
                        confidence=min(a.confidence, b.confidence),
                    )
                    break
    out: list[TextBox] = []
    for i, g in enumerate(glyphs):
        if i in consumed:
            if i in merged:
                out.append(merged[i])
            continue
        out.append(g)
    return out


def read_text_boxes(gray: np.ndarray, min_score: float = 0.35) -> list[TextBox]:
    """Read text lines off a rendered sheet (fallback reader).

    Returns ``room_labels.TextBox`` objects so the production parsing and
    assignment functions can consume them unchanged.
    """
    thr = _otsu(gray)
    ink = gray < thr
    labels, _ = ndimage.label(ink)
    glyphs: list[TextBox] = []
    for sl in ndimage.find_objects(labels):
        if sl is None:
            continue
        y0, y1 = sl[0].start, sl[0].stop
        x0, x1 = sl[1].start, sl[1].stop
        sub = ink[y0:y1, x0:x1]
        area = int(sub.sum())
        w, h = x1 - x0, y1 - y0
        if area < 4 or w < 2 or h < 2:
            continue
        # linework: long thin strokes are not glyphs
        if (w >= 60 and h <= 4) or (h >= 60 and w <= 4) or w > 260 or h > 260:
            continue
        # drawing geometry: large rings (hole circles, detail callouts)
        if w >= 30 and h >= 30:
            continue
        for piece in _split_columns(sub):
            if piece.shape[1] < 2 or piece.shape[0] < 2:
                continue
            py, px = np.nonzero(piece)
            gy0 = y0 + int(py.min())
            gy1 = y0 + int(py.max()) + 1
            gx0 = x0 + int(px.min())
            gx1 = x0 + int(px.max()) + 1
            ch, score = _classify(gray[gy0:gy1, gx0:gx1])
            if score < min_score:
                continue
            glyphs.append(
                TextBox(
                    text=ch,
                    bbox=(gx0, gy0, gx1, gy1),
                    confidence=float(min(1.0, max(0.0, score))),
                )
            )

    glyphs = _merge_stacked_dots(glyphs)
    # group glyphs into text lines
    lines: list[dict] = []
    for b in sorted(glyphs, key=lambda b: (b.bbox[1], b.bbox[0])):
        placed = False
        for ln in lines:
            if _v_overlap(b.bbox, ln["bbox"]) >= 0.4:
                ln["glyphs"].append(b)
                ln["bbox"] = (
                    min(ln["bbox"][0], b.bbox[0]),
                    min(ln["bbox"][1], b.bbox[1]),
                    max(ln["bbox"][2], b.bbox[2]),
                    max(ln["bbox"][3], b.bbox[3]),
                )
                placed = True
                break
        if not placed:
            lines.append({"glyphs": [b], "bbox": b.bbox})

    out: list[TextBox] = []
    for ln in lines:
        gl = sorted(ln["glyphs"], key=lambda b: b.bbox[0])
        heights = [g.bbox[3] - g.bbox[1] for g in gl]
        max_h = float(max(heights)) if heights else 10.0
        size_est = max_h / 0.729 if max_h else 10.0
        # a wide gap on one baseline is a column break, not a word break
        segments: list[list[TextBox]] = [[gl[0]]]
        for prev, cur in zip(gl, gl[1:]):
            if cur.bbox[0] - prev.bbox[2] > max(0.9 * size_est, 14.0):
                segments.append([cur])
            else:
                segments[-1].append(cur)
        for seg in segments:
            chars: list[str] = []
            for i, g in enumerate(seg):
                if i:
                    prev = seg[i - 1]
                    gap = g.bbox[0] - prev.bbox[2]
                    if chars and chars[-1] == "'" and g.text == "'" and gap < 0.25 * size_est:
                        chars[-1] = '"'  # the two ticks of a double quote
                        continue
                    extra = gap - _expected_gap(prev.text, g.text, size_est)
                    if extra > 0.45 * _SPACE_FRAC * size_est:
                        chars.append(" ")
                chars.append(g.text)
            text = "".join(chars).strip()
            if not text:
                continue
            conf = float(np.mean([g.confidence for g in seg]))
            bbox = (
                min(g.bbox[0] for g in seg),
                min(g.bbox[1] for g in seg),
                max(g.bbox[2] for g in seg),
                max(g.bbox[3] for g in seg),
            )
            out.append(TextBox(text=text, bbox=bbox, confidence=round(conf, 3)))
    out.sort(key=lambda b: (b.bbox[1], b.bbox[0]))
    return out


def extract_text_boxes(gray: np.ndarray) -> tuple[list[TextBox], str]:
    """Production OCR when the engine is installed, else the fallback reader."""
    try:
        from room_labels import detect_text

        return detect_text(gray.astype(np.uint8), min_conf=0.30), "production-detect_text"
    except Exception:  # noqa: BLE001 - engine missing or failed in this env
        return read_text_boxes(gray), "fallback-glyph-template"


def ocr_engine_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _norm(text: str) -> str:
    t = text.strip().upper()
    t = t.replace("”", '"').replace("“", '"').replace("’", "'")
    t = t.replace("Ø", "DIA").replace("°", "DEG")
    t = re.sub(r"\s+", " ", t)
    return t


def trace_extracted(extracted: list[str], printed: list[str]) -> dict:
    """Classify each extracted string against the printed values."""
    pnorm = [_norm(p) for p in printed]
    traced, partial, untraced = [], [], []
    for e in extracted:
        n = _norm(e)
        if not n:
            continue
        if any(n == p for p in pnorm):
            traced.append(e)
        elif len(n) >= 3 and any(n in p for p in pnorm):
            partial.append(e)
        else:
            untraced.append(e)
    return {"traced": traced, "partial": partial, "untraced": untraced}


def dropped_printed(printed: list[str], extracted: list[str]) -> dict:
    """Classify each printed value against the extracted output."""
    enorms = [_norm(e) for e in extracted]
    recovered, fragment, dropped = [], [], []
    for p in printed:
        n = _norm(p)
        if any(e == n for e in enorms):
            recovered.append(p)
        elif len(n) >= 3 and any(len(e) >= 3 and e in n for e in enorms):
            fragment.append(p)
        else:
            dropped.append(p)
    return {"recovered": recovered, "fragment": fragment, "dropped": dropped}


def score_sheet(sheet: Sheet, variant: str, boxes: list[TextBox], reader: str) -> dict:
    """Score one sheet variant against its printed ground truth."""
    extracted_texts = [b.text for b in boxes]
    printed_texts = [p.text for p in sheet.printed]
    printed_dims = [p.text for p in sheet.printed if p.kind == "dim"]
    printed_labels = [p.text for p in sheet.printed if p.kind == "label"]

    trace = trace_extracted(extracted_texts, printed_texts)
    drop = dropped_printed(printed_texts, extracted_texts)
    drop_dims = dropped_printed(printed_dims, extracted_texts)
    drop_labels = dropped_printed(printed_labels, extracted_texts)

    dim_like = [t for t in extracted_texts if looks_like_dimension(t)]
    label_like = [t for t in extracted_texts if not looks_like_dimension(t)]

    # production label pipeline: rooms get names/numbers from the boxes
    labeled = label_spaces_from_sheet(None, sheet.spaces, pre_detected=boxes)
    n_spaces = len(sheet.spaces)
    exact = 0
    for idx, sp in enumerate(labeled.spaces):
        want = sheet.expected.get(idx)
        if want is None:
            continue
        if (sp.name, sp.number) == tuple(want):
            exact += 1

    n_ext = len(trace["traced"]) + len(trace["partial"]) + len(trace["untraced"])
    n_printed = len(printed_texts)
    return {
        "sheet": sheet.name,
        "family": sheet.family,
        "variant": variant,
        "reader": reader,
        "n_text_lines": len(boxes),
        "n_extracted": n_ext,
        "n_traced": len(trace["traced"]),
        "n_partial": len(trace["partial"]),
        "n_untraced": len(trace["untraced"]),
        "traced_share": (len(trace["traced"]) / n_ext) if n_ext else 0.0,
        "untraced_values": trace["untraced"],
        "n_printed": n_printed,
        "n_printed_dims": len(printed_dims),
        "n_printed_labels": len(printed_labels),
        "n_dropped_printed": len(drop["dropped"]),
        "dropped_share": (len(drop["dropped"]) / n_printed) if n_printed else 0.0,
        "n_dropped_dims": len(drop_dims["dropped"]),
        "dropped_dim_share": (
            len(drop_dims["dropped"]) / len(printed_dims) if printed_dims else 0.0
        ),
        "n_dropped_labels": len(drop_labels["dropped"]),
        "dropped_label_share": (
            len(drop_labels["dropped"]) / len(printed_labels) if printed_labels else 0.0
        ),
        "dropped_dim_values": drop_dims["dropped"],
        "n_dims_read": len(dim_like),
        "n_labels_read": len(label_like),
        "n_spaces": n_spaces,
        "n_spaces_labeled": labeled.n_labeled,
        "n_spaces_exact": exact,
        "n_unmatched_labels": len(labeled.unmatched_labels),
    }


def fmt_pct(x: float) -> str:
    return f"{100.0 * x:.1f}%"


def print_report(rows: list[dict]) -> None:
    head = (
        f"{'sheet':<14}{'var':<7}{'printed':>8}{'extracted':>10}{'traced':>9}"
        f"{'partial':>9}{'untraced':>10}{'dropped':>9}{'dim drop':>10}"
    )
    print(head)
    print("-" * len(head))
    for r in rows:
        print(
            f"{r['sheet']:<14}{r['variant']:<7}{r['n_printed']:>8}{r['n_extracted']:>10}"
            f"{fmt_pct(r['traced_share']):>9}"
            f"{r['n_partial']:>9}{r['n_untraced']:>10}"
            f"{fmt_pct(r['dropped_share']):>9}{fmt_pct(r['dropped_dim_share']):>10}"
        )
    print()
    print(
        f"{'aggregate':<14}{'var':<7}{'printed':>8}{'extracted':>10}{'traced':>9}"
        f"{'partial':>9}{'untraced':>10}{'dropped':>9}{'dim drop':>10}"
    )
    print("-" * len(head))
    for variant in ("clean", "dirty"):
        sel = [r for r in rows if r["variant"] == variant]
        if not sel:
            continue
        np_ = sum(r["n_printed"] for r in sel)
        ne = sum(r["n_extracted"] for r in sel)
        nt = sum(r["n_traced"] for r in sel)
        npar = sum(r["n_partial"] for r in sel)
        nu = sum(r["n_untraced"] for r in sel)
        nd = sum(r["n_dropped_printed"] for r in sel)
        ndd = sum(r["n_dropped_dims"] for r in sel)
        ndim = sum(r["n_printed_dims"] for r in sel)
        print(
            f"{'ALL':<14}{variant:<7}{np_:>8}{ne:>10}"
            f"{fmt_pct(nt / ne if ne else 0):>9}{npar:>9}{nu:>10}"
            f"{fmt_pct(nd / np_ if np_ else 0):>9}"
            f"{fmt_pct(ndd / ndim if ndim else 0):>10}"
        )


def _seed_of(name: str) -> int:
    """Stable per-sheet seed for the degradation (no hash randomization)."""
    return sum(ord(c) * (i + 1) for i, c in enumerate(name))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seeds", type=int, default=2, help="sheets per generated family")
    ap.add_argument("--json", type=Path, default=None, help="write the raw rows as JSON")
    args = ap.parse_args()

    print(f"OCR engine (rapidocr_onnxruntime) available: {ocr_engine_available()}")
    print("reader: production OCR if available, else the fallback glyph-template reader\n")

    sheets = build_sheets(args.seeds)
    rows: list[dict] = []
    for sheet in sheets:
        for variant in ("clean", "dirty"):
            img = sheet.image if variant == "clean" else degrade(sheet.image, _seed_of(sheet.name))
            boxes, reader = extract_text_boxes(img)
            rows.append(score_sheet(sheet, variant, boxes, reader))

    print_report(rows)

    print("\nper-sheet detail (clean -> dirty):")
    for sheet in sheets:
        c = next(r for r in rows if r["sheet"] == sheet.name and r["variant"] == "clean")
        d = next(r for r in rows if r["sheet"] == sheet.name and r["variant"] == "dirty")
        print(
            f"  {sheet.name:<14} traced {fmt_pct(c['traced_share'])}"
            f" -> {fmt_pct(d['traced_share'])}"
            f" | dropped {fmt_pct(c['dropped_share'])} -> {fmt_pct(d['dropped_share'])}"
            f" | dim dropped {c['n_dropped_dims']}/{c['n_printed_dims']}"
            f" -> {d['n_dropped_dims']}/{d['n_printed_dims']}"
            f" | spaces exact {c['n_spaces_exact']}/{c['n_spaces']}"
            f" -> {d['n_spaces_exact']}/{d['n_spaces']}"
        )
        if c["untraced_values"]:
            print(f"      clean untraced: {c['untraced_values']}")
        if d["untraced_values"]:
            print(f"      dirty untraced: {d['untraced_values']}")

    if args.json:
        args.json.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        print(f"\nrows written to {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
