"""Screen capture (mss) and on-device OCR (macOS Vision framework)."""
import io

import mss
import objc
import Vision
from Foundation import NSData
from PIL import Image, ImageChops


def monitors():
    with mss.MSS() as sct:
        # index 0 is the union of all monitors; real ones start at 1
        return [
            {"index": i, "left": m["left"], "top": m["top"], "width": m["width"], "height": m["height"]}
            for i, m in enumerate(sct.monitors) if i > 0
        ]


def grab(sct, region):
    shot = sct.grab(region)
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def grab_monitor_png(index, max_width=1600):
    with mss.MSS() as sct:
        img = grab(sct, sct.monitors[index])
    if img.width > max_width:
        img = img.resize((max_width, int(img.height * max_width / img.width)))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def fingerprint(img):
    return img.convert("L").resize((96, max(1, int(96 * img.height / img.width))))


def changed(a, b, threshold=2.0):
    if a is None or b is None or a.size != b.size:
        return True
    diff = ImageChops.difference(a, b)
    hist = diff.histogram()
    mean = sum(i * n for i, n in enumerate(hist)) / max(1, sum(hist))
    return mean > threshold


def _recognize(png, languages, min_confidence):
    with objc.autorelease_pool():
        data = NSData.dataWithBytes_length_(png, len(png))
        handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
        req = Vision.VNRecognizeTextRequest.alloc().init()
        req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        req.setRecognitionLanguages_(languages)
        req.setUsesLanguageCorrection_(True)
        ok, err = handler.performRequests_error_([req], None)
        if not ok:
            raise RuntimeError(f"Vision OCR failed: {err}")
        lines = []
        for obs in req.results() or []:
            cands = obs.topCandidates_(1)
            if not cands:
                continue
            c = cands[0]
            if c.confidence() < min_confidence:
                continue
            box = obs.boundingBox()  # normalized, origin bottom-left
            lines.append({
                "text": str(c.string()),
                "x": box.origin.x, "y": 1 - (box.origin.y + box.size.height),
                "w": box.size.width, "h": box.size.height,
                "conf": float(c.confidence()),
            })
        return lines


def _hangul_ratio(text):
    chars = [c for c in text if not c.isspace()]
    return sum(1 for c in chars if "\uac00" <= c <= "\ud7a3") / max(1, len(chars))


def _overlaps(a, b):
    """Two boxes cover mostly the same line of text."""
    v = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    h = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    return v > 0.5 * min(a["h"], b["h"]) and h > 0.3 * min(a["w"], b["w"])


def ocr_lines(img, min_confidence=0.3):
    """Japanese lines with boxes as fractions of the image: [{text, x, y, w, h}] (y from the top).

    The Japanese recognizer turns Korean text into kanji-looking garbage (부산광역시 -> 副子星子),
    so a Korean pass runs too, and Japanese lines lying where Hangul was found are dropped.
    """
    # Small text OCRs better when upscaled.
    if img.height < 400:
        scale = 2
        img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    png = buf.getvalue()
    ja = _recognize(png, ["ja-JP", "en-US"], min_confidence)
    if ja:
        korean = [k for k in _recognize(png, ["ko-KR", "en-US"], 0.3) if _hangul_ratio(k["text"]) >= 0.5]
        ja = [ln for ln in ja if not any(_overlaps(ln, k) for k in korean)]
    ja.sort(key=lambda t: (round(t["y"], 2), t["x"]))
    return ja


def ocr(img, min_confidence=0.3):
    """Return recognized text lines, top to bottom."""
    return [ln["text"] for ln in ocr_lines(img, min_confidence)]


def group_blocks(lines):
    """Group lines (in screen points) into paragraphs / speech bubbles.

    A line joins a block when it starts just below the block's last line and overlaps it horizontally.
    """
    blocks = []
    for ln in sorted(lines, key=lambda t: (t["top"], t["left"])):
        right, bottom = ln["left"] + ln["width"], ln["top"] + ln["height"]
        target = None
        for b in reversed(blocks):
            last = b["lines"][-1]
            gap = ln["top"] - (last["top"] + last["height"])
            overlap = min(right, b["left"] + b["width"]) - max(ln["left"], b["left"])
            if -0.5 * ln["height"] <= gap <= 0.9 * max(ln["height"], last["height"]) and overlap > 0:
                target = b
                break
        if target is None:
            blocks.append({"left": ln["left"], "top": ln["top"], "width": ln["width"],
                           "height": ln["height"], "lines": [ln]})
            continue
        b = target
        b_right = max(b["left"] + b["width"], right)
        b_bottom = max(b["top"] + b["height"], bottom)
        b["left"] = min(b["left"], ln["left"])
        b["top"] = min(b["top"], ln["top"])
        b["width"], b["height"] = b_right - b["left"], b_bottom - b["top"]
        b["lines"].append(ln)
    # reading order: rows (blocks starting at about the same height) top to bottom, each left to right
    blocks.sort(key=lambda b: b["top"])
    rows = []
    for b in blocks:
        if rows and b["top"] - rows[-1][0]["top"] < 0.5 * rows[-1][0]["lines"][0]["height"]:
            rows[-1].append(b)
        else:
            rows.append([b])
    return [b for row in rows for b in sorted(row, key=lambda b: b["left"])]
