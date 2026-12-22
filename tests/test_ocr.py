"""OCR (text_find): tesseract's TSV parsed into words, words and phrases
matched, every match mapped from a shot's image pixels back to global
logical coordinates, and the tool registering the capture it read."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from hypranium import ocr, shots
from hypranium import server as srv

HEADER = "\t".join(["level", "page_num", "block_num", "par_num", "line_num", "word_num",
                    "left", "top", "width", "height", "conf", "text"])


def _row(text, x, y, w, h, conf=96.0, line=1, word=1):
    return "\t".join(["5", "1", "1", "1", str(line), str(word),
                     str(x), str(y), str(w), str(h), f"{conf}", text])


TSV = "\n".join([HEADER,
                 _row("Send", 22, 30, 85, 27, 96.1, word=1),
                 _row("message", 125, 37, 157, 27, 95.9, word=2)]) + "\n"
WORDS = ocr.parse_tsv(TSV)


def _shot(kind="window", origin=(0.0, 0.0), size=(1000.0, 800.0), scale=1.0,
          image=(1000, 800)):
    return shots.add(kind=kind, origin=origin, size=size, scale=scale, image=image)


def _fake_tesseract(monkeypatch, stdout=TSV):
    """tesseract as subprocess.run, recording each call."""
    calls = []

    def run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return SimpleNamespace(returncode=0, stdout=stdout.encode(), stderr=b"")

    monkeypatch.setattr(ocr.subprocess, "run", run)
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")
    return calls


# --- TSV parsing ----------------------------------------------------------------------


def test_parse_tsv_keeps_words_and_drops_noise():
    rows = [
        HEADER,
        _row("Send", 22, 30, 85, 27, 96.1),
        _row("blur", 1, 2, 3, 4, 12.0),  # under the confidence threshold
        _row("", 1, 2, 3, 4, 90.0),  # no word
        "5\t1\t1\t1\t1\t1\tx\t30\t85\t27\t96\tbad extents",  # unreadable numbers
    ]
    assert ocr.parse_tsv("\n".join(rows)) == [
        {"text": "Send", "confidence": 96, "line": ("1", "1", "1", "1"),
         "x": 22, "y": 30, "width": 85, "height": 27},
    ]


# --- matching -------------------------------------------------------------------------


def test_match_finds_a_word_by_substring_case_insensitively():
    assert [h["text"] for h in ocr.match(WORDS, "send")] == ["Send"]


def test_match_exact_keeps_whole_words_only():
    assert ocr.match(WORDS, "send", exact=True) == []
    assert [h["text"] for h in ocr.match(WORDS, "Send", exact=True)] == ["Send"]


def test_match_joins_a_phrase_across_consecutive_words():
    [hit] = ocr.match(WORDS, "Send message")
    assert hit["text"] == "Send message"
    assert (hit["x"], hit["y"], hit["width"], hit["height"]) == (22, 30, 260, 34)
    assert hit["confidence"] == 96


def test_match_never_joins_a_phrase_across_lines():
    words = ocr.parse_tsv("\n".join([HEADER, _row("Send", 0, 0, 10, 10, line=1),
                                    _row("message", 0, 20, 10, 10, line=2)]))
    assert ocr.match(words, "Send message") == []


# --- coordinate mapping ---------------------------------------------------------------


def test_locate_maps_image_pixels_through_the_shots_transform():
    sh = _shot(origin=(100, 50), size=(400, 300), scale=2.0, image=(800, 600))
    [hit] = ocr.locate(sh, WORDS[:1], "Send")
    assert hit["bounds"] == {"x": 111.0, "y": 65.0, "width": 42.5, "height": 13.5}
    assert hit["click_at"] == pytest.approx([132.2, 71.8])


def test_locate_folds_a_fractional_scale():
    sh = _shot(kind="monitor", origin=(10, 20), size=(1280, 720), scale=1.5,
               image=(1920, 1080))
    word = {"text": "Ok", "confidence": 90, "line": ("1",) * 4,
            "x": 30, "y": 60, "width": 30, "height": 15}
    [hit] = ocr.locate(sh, [word], "Ok")
    assert hit["bounds"] == {"x": 30.0, "y": 60.0, "width": 20.0, "height": 10.0}


def test_locate_orders_by_confidence_then_height():
    low = {"text": "Send", "confidence": 60, "line": ("1",) * 4,
           "x": 0, "y": 0, "width": 10, "height": 10}
    high = {**low, "confidence": 90, "y": 50}
    sh = _shot()
    assert [h["confidence"] for h in ocr.locate(sh, [low, high], "Send")] == [90, 60]


# --- tesseract process ----------------------------------------------------------------


def test_read_says_tesseract_is_missing(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: None)
    with pytest.raises(ocr.OcrError, match="tesseract"):
        ocr.read(b"IMG")


def test_read_reports_tesseract_failure(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")

    def fail(argv, **kwargs):
        return SimpleNamespace(returncode=1, stdout=b"", stderr=b"cannot read input")

    monkeypatch.setattr(ocr.subprocess, "run", fail)
    with pytest.raises(ocr.OcrError, match="cannot read input"):
        ocr.read(b"IMG")


def test_read_reports_a_timeout(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")

    def hang(argv, **kwargs):
        raise ocr.subprocess.TimeoutExpired(cmd="tesseract", timeout=60)

    monkeypatch.setattr(ocr.subprocess, "run", hang)
    with pytest.raises(ocr.OcrError, match="did not finish"):
        ocr.read(b"IMG")


def test_ppm_is_raw_rgb_with_a_header():
    assert ocr.ppm(2, 1, b"\x01\x02\x03\x04\x05\x06") == b"P6 2 1 255\n\x01\x02\x03\x04\x05\x06"


# --- find -----------------------------------------------------------------------------


def test_find_returns_matches_in_global_coordinates_with_the_shot_id(monkeypatch):
    sh = _shot(origin=(100, 50), size=(400, 300), scale=2.0, image=(800, 600))
    _fake_tesseract(monkeypatch)
    out = ocr.find(sh, b"IMG", "Send")
    assert (out["shot"], out["query"], out["matches"], out["words_read"]) == (
        sh.id, "Send", 1, 2)
    assert out["results"][0]["bounds"]["x"] == 111.0
    assert "detail" not in out


def test_find_uses_the_shot_kind_for_page_segmentation(monkeypatch):
    window = _shot(kind="window")
    monitor = _shot(kind="monitor")
    calls = _fake_tesseract(monkeypatch)
    ocr.find(window, b"IMG", "Send")
    ocr.find(monitor, b"IMG", "Send")
    assert calls[0]["argv"] == ["tesseract", "stdin", "stdout", "--psm", "6", "tsv"]
    assert calls[1]["argv"][4] == "11"
    assert calls[0]["input"] == b"IMG"


def test_find_with_no_match_says_how_many_words_were_read(monkeypatch):
    sh = _shot()
    _fake_tesseract(monkeypatch)
    out = ocr.find(sh, b"IMG", "nope")
    assert (out["matches"], out["results"]) == (0, [])
    assert "'nope'" in out["detail"] and "2 words" in out["detail"]


def test_find_refuses_empty_text(monkeypatch):
    sh = _shot()
    with pytest.raises(ocr.OcrError, match="text is required"):
        ocr.find(sh, b"IMG", "   ")


def test_find_min_confidence_drops_every_word(monkeypatch):
    sh = _shot()
    _fake_tesseract(monkeypatch)
    assert ocr.find(sh, b"IMG", "Send", min_confidence=99)["words_read"] == 0


def test_find_limit_caps_results_but_counts_every_match(monkeypatch):
    sh = _shot()
    _fake_tesseract(monkeypatch)
    out = ocr.find(sh, b"IMG", "e", limit=1)  # both words contain an e
    assert out["matches"] == 2 and len(out["results"]) == 1


# --- the live path, when tesseract is installed ----------------------------------------


@pytest.mark.skipif(not ocr.available(), reason="tesseract is not installed")
def test_live_tesseract_reads_the_fixture_image():
    data = (Path(__file__).parent / "fixtures" / "ocr-text.png").read_bytes()
    sh = _shot(kind="region", size=(400, 96), image=(400, 96))
    out = ocr.find(sh, data, "Send")
    assert out["matches"] >= 1
    first = out["results"][0]
    assert first["text"] == "Send"
    assert 0 <= first["bounds"]["x"] < 100
    assert 10 <= first["bounds"]["y"] < 60
    phrase = ocr.find(sh, data, "Send message")
    assert phrase["matches"] >= 1
    assert "message" in phrase["results"][0]["text"]


# --- the tool -------------------------------------------------------------------------


def test_text_find_captures_registers_and_maps(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("HYPRANIUM_SCREENSHOT_MODE", "file")

    def fake_capture(window="", region="", scale=0.0, max_bytes=None, max_edge=None,
                     lossless=False):
        meta = {"target": "region", "geometry": [100, 50, 400, 300],
                "image": [800, 600], "format": "jpeg", "scale": 2.0}
        meta["_shot"] = {"raw": ["-g", "x"], "views": {}, "monitor": "eDP-1"}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv.shot, "capture", fake_capture)
    _fake_tesseract(monkeypatch)
    out = srv.text_find("Send", region="100,50,400x300")
    assert out["shot"] == "s1"
    assert shots.get("s1").origin == (100.0, 50.0)
    assert out["results"][0]["bounds"] == {"x": 111.0, "y": 65.0,
                                          "width": 42.5, "height": 13.5}


def test_text_find_reuses_an_existing_shots_pixels(monkeypatch):
    sh = _shot(kind="region", origin=(10, 20), size=(100, 100), image=(100, 100))
    pixels = bytes(100 * 100 * 3)
    monkeypatch.setattr(shots, "reference", lambda shot_id: (100, 100, pixels))
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [[], []])
    calls = _fake_tesseract(monkeypatch)
    out = srv.text_find("Send", shot=sh.id)
    assert out["shot"] == sh.id
    assert calls[0]["input"] == ocr.ppm(100, 100, pixels)


def test_text_find_refuses_a_shot_without_kept_pixels(monkeypatch):
    sh = _shot(kind="region")
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [[], []])
    with pytest.raises(ValueError, match="no pixels kept"):
        srv.text_find("Send", shot=sh.id)


def test_text_find_is_registered_under_the_prd_name():
    import asyncio

    names = {t.name for t in asyncio.run(srv.build_app().list_tools())}
    assert "text_find" in names
