"""OCR over a capture: Tesseract reads a shot's image and every match's box
is mapped back to global logical coordinates through that shot's transform
(its origin in global logical pixels and its scale), so a found string is a
clickable point as-is, and the result names the shot it came from.

The TSV parsing, the word and phrase matching and the page-segmentation
choice are ported from deskwright
(https://github.com/tristanmuzzu/deskwright), Apache-2.0, Copyright 2026
deskwright contributors (upstream ships no NOTICE file; the license text is
in THIRD_PARTY_NOTICES.md). Modified for hypranium: the image is read from
stdin, small captures are upscaled through ImageMagick instead of Pillow,
and the boxes map through a shot instead of a capture origin.
"""

from __future__ import annotations

import shutil
import subprocess
from typing import Any

from hypranium import shots

# OCR of UI text: below this confidence tesseract is mostly reading noise
MIN_CONFIDENCE = 55
# Page segmentation: psm 6 is "one uniform block of text" -- a window or a
# toolbar -- and psm 11 "sparse text", a whole desktop of separate widgets.
# Measured on deskwright: psm 6 reads a window's 35 words where psm 11 reads
# 16, and on a full screen psm 6 misses a calculator psm 11 finds.
PSM_REGION = 6
PSM_SCREEN = 11
LIMIT = 10
TIMEOUT_S = 60
# tesseract wants roughly 300dpi text and UI text at 1:1 is closer to 96, so
# a capture under this many pixels on its long edge is doubled first
UPSCALE_UNDER = 700


class OcrError(RuntimeError):
    """Tesseract is missing, failed or timed out. The capture is fine."""


def available() -> bool:
    """Whether tesseract is installed."""
    return shutil.which("tesseract") is not None


def ppm(width: int, height: int, rgb: bytes) -> bytes:
    """Raw RGB pixels as the binary PPM tesseract reads from stdin: the
    format of a shot's kept reference pixels, with no encoder."""
    return f"P6 {width} {height} 255\n".encode() + rgb


def parse_tsv(stdout: str, min_confidence: int = MIN_CONFIDENCE) -> list[dict[str, Any]]:
    """Tesseract's TSV as word dicts (text, confidence, line, box in image
    pixels), in its reading order, dropping rows with no word or a
    confidence under the threshold."""
    words: list[dict[str, Any]] = []
    for row in stdout.splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) < 12 or not cells[11].strip():
            continue
        try:
            confidence = float(cells[10])
            x, y, w, h = (int(c) for c in cells[6:10])
        except ValueError:
            continue
        if confidence < min_confidence:
            continue
        words.append({"text": cells[11], "confidence": round(confidence),
                      "line": tuple(cells[1:5]), "x": x, "y": y,
                      "width": w, "height": h})
    return words


def _upscale(data: bytes, size: tuple[int, int]) -> tuple[bytes, float]:
    """The image at double size when it is small, with the factor its pixels
    are then in. ImageMagick does it, as elsewhere in this repo; without it,
    or when it fails, the image is unchanged at 1.0."""
    long_edge = max(size)
    if long_edge == 0 or long_edge >= UPSCALE_UNDER:
        return data, 1.0
    exe = next((e for e in ("magick", "convert") if shutil.which(e)), None)
    if exe is None:
        return data, 1.0
    try:
        proc = subprocess.run(
            [exe, "-", "-resize", "200%", "png:-"],
            input=data, capture_output=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return data, 1.0
    if proc.returncode != 0 or not proc.stdout:
        return data, 1.0
    return proc.stdout, 2.0


def read(data: bytes, psm: int = PSM_REGION, min_confidence: int = MIN_CONFIDENCE,
         size: tuple[int, int] = (0, 0)) -> list[dict[str, Any]]:
    """Every legible word of an image (PNG, JPEG or PPM bytes), with
    tesseract on stdin so nothing is written to disk. `size` is the image's
    [width, height]: a small one is upscaled first and its boxes scaled back,
    so they stay in the image's own pixels."""
    if not available():
        raise OcrError("this needs tesseract (tesseract-ocr) and it is not installed")
    data, factor = _upscale(data, size)
    try:
        proc = subprocess.run(
            ["tesseract", "stdin", "stdout", "--psm", str(psm), "tsv"],
            input=data, capture_output=True, timeout=TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        raise OcrError(f"tesseract did not finish within {TIMEOUT_S}s") from None
    except OSError as exc:
        raise OcrError(f"could not run tesseract: {exc}") from None
    if proc.returncode != 0:
        raise OcrError(
            f"tesseract failed: {proc.stderr.decode(errors='replace').strip()[:300]}"
        )
    words = parse_tsv(proc.stdout.decode(errors="replace"), min_confidence)
    if factor != 1.0:
        for word in words:
            for key in ("x", "y", "width", "height"):
                word[key] = round(word[key] / factor)
    return words


def match(words: list[dict[str, Any]], needle: str,
          exact: bool = False) -> list[dict[str, Any]]:
    """Single words containing the needle, or exactly the needle with
    `exact` -- matching ignores case either way -- and for a multi-word
    needle, runs of consecutive words on one line, as one box per run."""
    wanted = needle.lower()

    def norm(s: str) -> str:
        return s.lower()

    hits = [dict(w) for w in words
            if norm(w["text"]) == wanted or (not exact and wanted in norm(w["text"]))]
    parts = wanted.split()
    if len(parts) > 1:
        for i in range(len(words) - len(parts) + 1):
            run = words[i:i + len(parts)]
            if any(w["line"] != run[0]["line"] for w in run):
                continue
            if [norm(w["text"]) for w in run] != parts:
                continue
            left = min(w["x"] for w in run)
            top = min(w["y"] for w in run)
            hits.append({
                "text": " ".join(w["text"] for w in run),
                "confidence": round(sum(w["confidence"] for w in run) / len(run)),
                "x": left, "y": top,
                "width": max(w["x"] + w["width"] for w in run) - left,
                "height": max(w["y"] + w["height"] for w in run) - top,
            })
    return hits


def locate(sh: shots.Shot, words: list[dict[str, Any]], needle: str,
           exact: bool = False) -> list[dict[str, Any]]:
    """The needle's matches, mapped from the image's pixels to global
    logical coordinates through the shot's transform, most confident first."""
    out = []
    for m in match(words, needle, exact):
        x, y = shots.to_global(sh, m["x"], m["y"])
        w, h = round(m["width"] / sh.scale, 1), round(m["height"] / sh.scale, 1)
        out.append({
            "text": m["text"],
            "confidence": m["confidence"],
            "bounds": {"x": x, "y": y, "width": w, "height": h},
            "click_at": [round(x + w / 2, 1), round(y + h / 2, 1)],
        })
    out.sort(key=lambda r: (-r["confidence"], r["bounds"]["y"]))
    return out


def find(sh: shots.Shot, data: bytes, needle: str, min_confidence: int | None = None,
         exact: bool = False, limit: int | None = None) -> dict[str, Any]:
    """OCR the image of shot `sh` for `needle`: its matches in global
    coordinates, and the shot id they map to. Kind picks the page
    segmentation: a monitor is a whole desktop, a window or region one block.
    None keeps the defaults (MIN_CONFIDENCE, LIMIT); 0 is a real threshold."""
    needle = needle.strip()
    if not needle:
        raise OcrError("text is required: the visible string to look for")
    psm = PSM_SCREEN if sh.kind == "monitor" else PSM_REGION
    threshold = MIN_CONFIDENCE if min_confidence is None else min_confidence
    cap = LIMIT if limit is None else limit
    if threshold < 0:
        raise ValueError(f"min_confidence must be 0 or more, not {threshold}")
    if cap < 1:
        raise ValueError(f"limit must be 1 or more, not {cap}")
    words = read(data, psm, threshold, size=sh.image)
    results = locate(sh, words, needle, exact)
    out: dict[str, Any] = {
        "shot": sh.id,
        "query": needle,
        "matches": len(results),
        "results": results[:cap],
        "words_read": len(words),
    }
    if not results:
        out["detail"] = (
            f"{len(words)} words were read and none matched {needle!r}. OCR misses "
            "icon-only buttons and low-contrast text; try ui_tree if the app has an "
            "accessibility tree, or screen_shot and look."
        )
    return out
