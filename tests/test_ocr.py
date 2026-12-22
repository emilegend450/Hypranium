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


def _fake_tesseract(monkeypatch, stdout=TSV, magick=None, magick_ok=True):
    """tesseract (and, when `magick` bytes are given, ImageMagick) as
    subprocess.run, recording each call in order."""
    calls = []

    def run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        if argv[0] != "tesseract":
            return SimpleNamespace(returncode=0 if magick_ok else 1,
                                   stdout=(magick or b"") if magick_ok else b"",
                                   stderr=b"")
        return SimpleNamespace(returncode=0, stdout=stdout.encode(), stderr=b"")

    installed = {"tesseract"} | ({"magick"} if magick is not None else set())
    monkeypatch.setattr(ocr.subprocess, "run", run)
    monkeypatch.setattr(
        ocr.shutil, "which", lambda name: f"/usr/bin/{name}" if name in installed else None)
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
    # exact is about word boundaries, never about case
    assert [h["text"] for h in ocr.match(WORDS, "send", exact=True)] == ["Send"]
    assert ocr.match(WORDS, "Sen", exact=True) == []


def test_match_joins_a_phrase_across_consecutive_words():
    [hit] = ocr.match(WORDS, "Send message")
    assert hit["text"] == "Send message"
    assert (hit["x"], hit["y"], hit["width"], hit["height"]) == (22, 30, 260, 34)
    assert hit["confidence"] == 96


def test_match_ignores_case_for_a_phrase():
    [hit] = ocr.match(WORDS, "send MESSAGE")
    assert hit["text"] == "Send message"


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


# --- multi-monitor seams --------------------------------------------------------------
# Pure fixtures: each shot carries its own origin and scale, so a point maps
# the same with no Hyprland session to read.


def _word(text, x, y, w=10, h=10, conf=90):
    return {"text": text, "confidence": conf, "line": ("1",) * 4,
            "x": x, "y": y, "width": w, "height": h}


def test_locate_maps_each_outputs_shot_with_its_own_origin_and_scale():
    # a 1x output at the origin, a HiDPI one to its right: the same pixel in
    # each shot lands in that shot's own global space
    left = _shot(kind="monitor", origin=(0, 0), size=(1920, 1080), image=(1920, 1080))
    right = _shot(kind="monitor", origin=(1920, 0), size=(1280, 720), scale=1.5,
                  image=(1920, 1080))
    [on_left] = ocr.locate(left, [_word("Ok", 60, 30, 30, 15)], "Ok")
    [on_right] = ocr.locate(right, [_word("Ok", 60, 30, 30, 15)], "Ok")
    assert (on_left["bounds"]["x"], on_left["bounds"]["y"]) == (60.0, 30.0)
    assert (on_right["bounds"]["x"], on_right["bounds"]["y"]) == (1960.0, 20.0)
    assert (on_right["bounds"]["width"], on_right["bounds"]["height"]) == (20.0, 10.0)


def test_locate_across_a_seam_in_one_shot_is_continuous():
    # one capture of the whole layout renders at the greatest scale among the
    # outputs it covers (screenshot._scale_for_rect), so a word on either side
    # of the seam maps with the shot's single scale
    seam = _shot(kind="monitor", origin=(0, 0), size=(3840, 1080), scale=2.0,
                 image=(7680, 2160))
    [near] = ocr.locate(seam, [_word("A", 3800, 100)], "A")
    [far] = ocr.locate(seam, [_word("B", 4200, 100)], "B")
    assert (near["bounds"]["x"], near["bounds"]["y"]) == (1900.0, 50.0)
    assert (far["bounds"]["x"], far["bounds"]["y"]) == (2100.0, 50.0)


def test_locate_keeps_a_negative_origin():
    # an output left of (or above) the primary one has negative global coords
    sh = _shot(kind="region", origin=(-2560, -180), size=(800, 600), image=(800, 600))
    [hit] = ocr.locate(sh, [_word("Ok", 30, 40)], "Ok")
    assert (hit["bounds"]["x"], hit["bounds"]["y"]) == (-2530.0, -140.0)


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


def test_read_reports_a_binary_it_cannot_start(monkeypatch):
    monkeypatch.setattr(ocr.shutil, "which", lambda name: "/usr/bin/tesseract")

    def gone(argv, **kwargs):
        raise FileNotFoundError("tesseract")

    monkeypatch.setattr(ocr.subprocess, "run", gone)
    with pytest.raises(ocr.OcrError, match="could not run tesseract"):
        ocr.read(b"IMG")


def test_ppm_is_raw_rgb_with_a_header():
    assert ocr.ppm(2, 1, b"\x01\x02\x03\x04\x05\x06") == b"P6 2 1 255\n\x01\x02\x03\x04\x05\x06"


# --- upscaling small captures ---------------------------------------------------------


def test_read_upscales_a_small_capture_when_imagemagick_is_there(monkeypatch):
    calls = _fake_tesseract(monkeypatch, magick=b"BIG")
    words = ocr.read(b"IMG", size=(400, 96))
    assert calls[0]["argv"] == ["magick", "-", "-resize", "200%", "png:-"]
    assert calls[0]["input"] == b"IMG"
    assert calls[1]["input"] == b"BIG"
    # boxes are scaled back to the capture's own pixels
    assert (words[0]["x"], words[0]["y"]) == (11, 15)


def test_read_without_imagemagick_ocrs_the_capture_as_is(monkeypatch):
    calls = _fake_tesseract(monkeypatch)  # no magick installed
    words = ocr.read(b"IMG", size=(400, 96))
    assert calls[0]["argv"][0] == "tesseract"
    assert calls[0]["input"] == b"IMG"
    assert words[0]["x"] == 22


def test_read_does_not_upscale_a_big_capture(monkeypatch):
    calls = _fake_tesseract(monkeypatch, magick=b"BIG")
    ocr.read(b"IMG", size=(1920, 1080))
    assert calls[0]["argv"][0] == "tesseract"


def test_a_failed_upscale_degrades_to_the_capture(monkeypatch):
    calls = _fake_tesseract(monkeypatch, magick=b"", magick_ok=False)
    words = ocr.read(b"IMG", size=(400, 96))
    assert calls[1]["input"] == b"IMG"
    assert words[0]["x"] == 22


def test_an_imagemagick_that_cannot_start_degrades_to_the_capture(monkeypatch):
    def run(argv, **kwargs):
        if argv[0] != "tesseract":
            raise FileNotFoundError("magick")
        return SimpleNamespace(returncode=0, stdout=TSV.encode(), stderr=b"")

    monkeypatch.setattr(ocr.subprocess, "run", run)
    monkeypatch.setattr(ocr.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert ocr.read(b"IMG", size=(400, 96))[0]["x"] == 22


def test_find_hands_the_shots_image_size_to_the_upscaler(monkeypatch):
    sh = _shot(kind="region", size=(400, 96), image=(400, 96))
    calls = _fake_tesseract(monkeypatch, magick=b"BIG")
    ocr.find(sh, b"IMG", "Send")
    assert calls[1]["input"] == b"BIG"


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


def test_find_zero_min_confidence_is_a_real_threshold(monkeypatch):
    # 0 keeps everything; it no longer falls back to the default 55
    low = "\n".join([HEADER, _row("faint", 1, 2, 3, 4, 10.0)]) + "\n"
    sh = _shot()
    _fake_tesseract(monkeypatch, stdout=low)
    assert ocr.find(sh, b"IMG", "faint", min_confidence=0)["matches"] == 1
    _fake_tesseract(monkeypatch, stdout=low)
    assert ocr.find(sh, b"IMG", "faint")["words_read"] == 0


def test_find_refuses_a_limit_below_one():
    with pytest.raises(ValueError, match="limit"):
        ocr.find(_shot(), b"IMG", "Send", limit=0)


def test_find_refuses_a_negative_min_confidence():
    with pytest.raises(ValueError, match="min_confidence"):
        ocr.find(_shot(), b"IMG", "Send", min_confidence=-1)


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


def test_text_find_captures_go_through_the_trust_path(monkeypatch):
    # every capture notifies (HYPRANIUM_MARK) and re-arms the strict seat
    # guard, as screenshot's and marks' captures do
    sh = _shot(kind="region", origin=(100, 50), size=(400, 300), image=(400, 300))
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [[], []])

    def grab(window="", region="", scale=0.0, stable=False, lossless=False):
        meta = {"target": "region", "geometry": [100, 50, 400, 300],
                "image": [800, 600], "format": "jpeg", "scale": 2.0}
        meta["_shot"] = {"raw": ["-g", "x"], "views": {}, "monitor": "eDP-1"}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", grab)
    _fake_tesseract(monkeypatch)
    noted, seated = [], []
    monkeypatch.setattr(srv.trust, "notify_capture", lambda: noted.append(True))
    monkeypatch.setattr(srv.trust, "remember_seat", lambda: seated.append(True))
    srv.text_find("Send", shot=sh.id)  # the recapture, no kept pixels
    srv.text_find("Send", region="100,50,400x300")
    assert len(noted) == 2 and len(seated) == 2


def test_text_find_freshens_a_window_before_capturing_it(monkeypatch):
    # a hidden or suspended window can show stale pixels until it gets a frame
    fresh = []
    monkeypatch.setattr(srv, "_resolve_window", lambda w: {"address": "0xa1"})
    monkeypatch.setattr(srv, "_freshen", lambda client: fresh.append(client["address"]))

    def grab(window="", region="", scale=0.0, stable=False, lossless=False):
        meta = {"target": "window", "window": "0xa1", "geometry": [0, 0, 100, 100],
                "image": [100, 100], "format": "jpeg", "scale": 1.0, "visible": True}
        meta["_shot"] = {"raw": [], "views": {}, "monitor": "eDP-1", "stable_id": ""}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", grab)
    _fake_tesseract(monkeypatch)
    srv.text_find("Send", window="0xa1")
    assert fresh == ["0xa1"]


def test_text_find_keeps_the_captures_note(monkeypatch):
    # a hidden window's capture may be stale: the note must reach the result,
    # never be dropped with the metadata
    note = ("not on screen (no monitor is showing its workspace 9): it may show how it "
            "last looked, and a click at these points hits what is shown there")
    monkeypatch.setattr(srv, "_resolve_window", lambda w: {"address": "0xa1"})
    monkeypatch.setattr(srv, "_freshen", lambda client: None)

    def grab(window="", region="", scale=0.0, stable=False, lossless=False):
        meta = {"target": "window", "window": "0xa1", "geometry": [0, 0, 100, 100],
                "image": [100, 100], "format": "jpeg", "scale": 1.0,
                "visible": False, "note": note}
        meta["_shot"] = {"raw": [], "views": {}, "monitor": "eDP-1", "stable_id": ""}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", grab)
    _fake_tesseract(monkeypatch)
    assert srv.text_find("Send", window="0xa1")["note"] == note


def test_text_find_validates_its_thresholds():
    with pytest.raises(ValueError, match="min_confidence"):
        srv.text_find("Send", min_confidence=-1)
    with pytest.raises(ValueError, match="limit"):
        srv.text_find("Send", limit=0)


def test_text_find_reuses_an_existing_shots_pixels(monkeypatch):
    sh = _shot(kind="region", origin=(10, 20), size=(100, 100), image=(100, 100))
    pixels = bytes(100 * 100 * 3)
    monkeypatch.setattr(shots, "reference", lambda shot_id: (100, 100, pixels))
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [[], []])
    calls = _fake_tesseract(monkeypatch)
    out = srv.text_find("Send", shot=sh.id)
    assert out["shot"] == sh.id
    assert calls[0]["input"] == ocr.ppm(100, 100, pixels)


def test_text_find_recaptures_a_shot_when_no_pixels_are_kept(monkeypatch):
    # read-only mode keeps no reference pixels: text_find captures the shot's
    # own region again and maps through the fresh transform
    sh = _shot(kind="region", origin=(100, 50), size=(400, 300), image=(400, 300))
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [[], []])
    captured = {}

    def fake_grab(window="", region="", scale=0.0, stable=False, lossless=False):
        captured["window"], captured["region"] = window, region
        meta = {"target": "region", "geometry": [100, 50, 400, 300],
                "image": [800, 600], "format": "jpeg", "scale": 2.0}
        meta["_shot"] = {"raw": ["-g", "x"], "views": {}, "monitor": "eDP-1"}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", fake_grab)
    _fake_tesseract(monkeypatch)
    out = srv.text_find("Send", shot=sh.id)
    assert (captured["window"], captured["region"]) == ("", "100,50,400x300")
    assert out["shot"] == "s2"  # the fresh capture, not the one passed in
    assert out["results"][0]["bounds"]["x"] == 111.0  # 100 + 22 / 2, the fresh scale


MONITORS = [{"name": "eDP-1", "id": 0, "x": 0, "y": 0, "width": 1920, "height": 1080,
             "scale": 1.0, "focused": True, "activeWorkspace": {"id": 1},
             "specialWorkspace": {"id": 0}}]
APP = {"address": "0xa1", "class": "app", "at": [100, 50], "size": [400, 300],
       "workspace": {"id": 1}, "monitor": 0, "stableId": "18000010"}


def test_text_find_recaptures_a_window_shot_by_its_window(monkeypatch):
    sh = shots.add(kind="window", origin=(100, 50), size=(400, 300), scale=2.0,
                   image=(800, 600), window="0xa1")
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [MONITORS, [APP]])
    captured = {}

    def fake_grab(window="", region="", scale=0.0, stable=False, lossless=False):
        captured["window"], captured["region"] = window, region
        meta = {"target": "window", "window": "0xa1", "geometry": [100, 50, 400, 300],
                "image": [800, 600], "format": "jpeg", "scale": 2.0, "visible": True}
        meta["_shot"] = {"raw": ["-g", "x"], "views": {}, "monitor": "eDP-1",
                         "stable_id": "18000010"}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", fake_grab)
    _fake_tesseract(monkeypatch)
    out = srv.text_find("Send", shot=sh.id)
    assert (captured["window"], captured["region"]) == ("0xa1", "")
    assert out["shot"] == "s2"


def test_text_find_recaptures_a_window_zoom_by_its_exact_box(monkeypatch):
    # a zoom of a window is smaller than the window: re-capturing the whole
    # window would read (and page-segment) far more than the shot showed
    sh = shots.add(kind="zoom", origin=(100, 50), size=(200, 150), scale=1.0,
                   image=(200, 150), window="0xa1")
    monkeypatch.setattr(srv.hyprctl, "batch_query", lambda cmds: [MONITORS, [APP]])
    captured = {}

    def fake_grab(window="", region="", scale=0.0, stable=False, lossless=False):
        captured["window"], captured["region"] = window, region
        meta = {"target": "region", "geometry": [100, 50, 200, 150],
                "image": [200, 150], "format": "jpeg", "scale": 1.0}
        meta["_shot"] = {"raw": ["-g", "x"], "views": {}, "monitor": "eDP-1"}
        return b"\xff\xd8jpeg", meta

    monkeypatch.setattr(srv, "_grab_env", fake_grab)
    _fake_tesseract(monkeypatch)
    srv.text_find("Send", shot=sh.id)
    assert (captured["window"], captured["region"]) == ("", "100,50,200x150")


def test_text_find_is_registered_under_the_prd_name():
    import asyncio

    names = {t.name for t in asyncio.run(srv.build_app().list_tools())}
    assert "text_find" in names
