"""Make example screenshots from the real pipeline (OCR -> analysis -> Apple translation).

The overlay windows are hidden from screen capture on purpose, so instead this renders a sample
Japanese page, runs it through the app's own code, and draws the app's own overlay/label pages
over it in headless Chrome.

Run from the project folder:  .venv/bin/python docs/demo/make_screenshots.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
OUT = os.path.join(ROOT, "docs", "screenshots")
sys.path.insert(0, ROOT)

from PIL import Image  # noqa: E402

import app  # noqa: E402
import usage  # noqa: E402
import vocab  # noqa: E402

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
W, H = 1280, 800
PROFILE = tempfile.mkdtemp(prefix="tm-chrome-")

# demo vocabulary: words "known by sound" (shown in yellow) without touching the user's vocab.json
DEMO_SOUND = {"ともだち", "べんきょう", "かんたん", "としょかん"}
DEMO_KANJI = {"今日", "日本"}


def demo_status(base, base_reading, has_kanji):
    if has_kanji and base in DEMO_KANJI:
        return "known"
    if base_reading in DEMO_SOUND:
        return "sound" if has_kanji else "known"
    return "new"


vocab.status = demo_status

STATE = {}
PAGES = {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/state":
            if "since=-1" not in self.path:
                time.sleep(20)  # nothing changes: hold the long-poll open
            return self._send(json.dumps(STATE, ensure_ascii=False).encode(), "application/json")
        if path in PAGES:
            return self._send(PAGES[path].encode(), "text/html; charset=utf-8")
        files = {"/overlay": "static/overlay.html", "/labels": "static/labels.html", "/panel": "static/index.html",
                 "/scene.html": "docs/demo/scene.html"}
        if path in files:
            with open(os.path.join(ROOT, files[path]), "rb") as f:
                return self._send(f.read(), "text/html; charset=utf-8")
        if path == "/scene.png":
            with open(os.path.join(OUT, "_scene.png"), "rb") as f:
                return self._send(f.read(), "image/png")
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        self._send(b"{}", "application/json")


def shot(url, out, w, h):
    subprocess.run(
        [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
         f"--user-data-dir={PROFILE}", f"--window-size={w},{h}", "--timeout=5000",
         f"--screenshot={out}", url],
        check=True, capture_output=True, timeout=60,
    )
    print("저장:", os.path.relpath(out, ROOT))


def composite(name, overlay_box=None, collapsed=False, font=20):
    """Scene + label layer (full screen) + overlay window, as the user would see them."""
    ov = ""
    if overlay_box:
        x, y, w, h = overlay_box
        ov = f'<iframe src="/overlay" style="position:absolute;left:{x}px;top:{y}px;width:{w}px;height:{h}px;border:0"></iframe>'
    PAGES[f"/{name}"] = f"""<!DOCTYPE html><html><body style="margin:0;width:{W}px;height:{H}px;background:url(/scene.png)">
<script>
localStorage.setItem("ov.collapsed", "{1 if collapsed else 0}");
localStorage.setItem("ov.fs", "{font}");
localStorage.setItem("ov.ruby", "smart");
</script>
<iframe src="/labels" style="position:absolute;left:0;top:0;width:{W}px;height:{H}px;border:0"></iframe>
{ov}
</body></html>"""
    return f"/{name}"


def main():
    os.makedirs(OUT, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    # 1. the "screen": a Japanese page
    shot(f"{base}/scene.html", os.path.join(OUT, "_scene.png"), W, H)
    img = Image.open(os.path.join(OUT, "_scene.png")).convert("RGB")

    # 2. the app's pipeline on it
    region = {"left": 0, "top": 0, "width": W, "height": H}
    blocks = app.read_blocks(img, region)
    sentences = []
    for b in blocks:
        b["s0"] = len(sentences)
        sentences += app.build_sentences(b["text"])
        b["s1"] = len(sentences)
    app.translator.start()
    for _ in range(80):
        if app.translator.status not in ("starting", "missing"):
            break
        time.sleep(0.25)
    if not app.translator.ready:
        sys.exit(f"Apple 번역기를 쓸 수 없습니다: {app.translator.status}")
    texts = [b["text"] for b in blocks]
    app.run_local_translate("\n".join(texts), texts, "apple")
    for b in blocks:
        print(" ", repr(b["text"]), "->", app.state["block_tr"].get(b["text"]))

    selected = None
    for si, groups in enumerate(sentences):
        for gi, g in enumerate(groups):
            for ti, t in enumerate(g["tokens"]):
                if t["base"] == "簡単" and selected is None:
                    selected = {"si": si, "gi": gi, "ti": ti}

    text = "\n".join(texts)
    STATE.update({
        "version": 1, "paused": False, "status": "watching", "text": text, "sentences": sentences,
        "analysis": None, "analysis_text": "", "analyzing": False, "error": "", "selected": None,
        "local_translation": app.state["local_translation"], "local_text": text,
        "translator_status": "ready", "translator_msg": "", "blocks": blocks,
        "block_tr": app.state["block_tr"], "label_origin": [0, 0], "region": region,
        "auto_explain": False, "labels": "tr", "vocab_counts": {"sound": 4, "kanji": 2}, "model": "",
        "engine": "apple", "engine_used": "apple", "engine_note": "", "keys_set": {"google": False, "azure": False, "deepl": False},
        "free_only": {"google": True, "azure": True, "deepl": True}, "azure_region": "", "deepl_plan": "",
        "usage": {"month": time.strftime("%Y-%m"), **usage.snapshot(5.0), "google_chars": 0, "azure_chars": 0, "deepl_chars": 0,
                  "google_usd": 0, "azure_usd": 0, "deepl_usd": 0,
                  "claude_usd": 0, "claude_budget": 5.0, "claude_calls": 0, "claude_tokens": 0},
    })

    # 3. screenshots
    shot(base + composite("c1", overlay_box=(60, 700, 640, 44), collapsed=True), os.path.join(OUT, "1_위치별_자막.png"), W, H)
    STATE["labels"] = "full"
    shot(base + composite("c2", overlay_box=(60, 700, 640, 44), collapsed=True), os.path.join(OUT, "2_원문+번역_자막.png"), W, H)
    STATE["labels"] = "off"
    STATE["selected"] = selected
    shot(base + composite("c3", overlay_box=(40, 400, 700, 392), font=19), os.path.join(OUT, "3_오버레이_덩어리별.png"), W, H)
    shot(f"{base}/panel", os.path.join(OUT, "4_상세창.png"), 1100, 900)
    os.remove(os.path.join(OUT, "_scene.png"))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
