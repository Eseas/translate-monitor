"""Translate Monitor: watches a screen region, OCRs Japanese, and explains it.

Run:  .venv/bin/python app.py   then open http://127.0.0.1:8765
"""
import json
import re
import os
import subprocess
import threading
import time
import traceback
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import mss
import Quartz

import dictionary
import engines
import hotkeys
import llm
import morph
import screen
import usage
import vocab
from translate_local import STATUS_KO, LocalTranslator

HOST, PORT = "127.0.0.1", int(os.environ.get("TM_PORT", "8765"))
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
INTERVAL = 1.0          # seconds between screen checks
STABLE_SECONDS = 1.2    # text must stay the same this long before asking Claude
LOCAL_STABLE_SECONDS = 0.4  # ...and this long before the (free) on-device translation

PRIVACY_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"

CONTENT_POS = {"名詞", "代名詞", "動詞", "形容詞", "形状詞", "副詞", "連体詞", "接続詞", "感動詞", "接頭辞"}


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {"region": None, "auto_explain": False}


def save_config():
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=1)


config = load_config()
state_lock = threading.Lock()
state = {
    "version": 0,
    "paused": False,
    "status": "idle",
    "text": "",
    "sentences": [],
    "analysis": None,
    "analysis_text": "",
    "analyzing": False,
    "error": "",
    "selected": None,
    "local_translation": "",
    "local_text": "",
    "translator_status": "missing",
    "translator_msg": "",
    "blocks": [],
    "block_tr": {},
    "engine_used": "apple",
    "engine_note": "",
    "label_origin": None,
    "background": False,  # overlay hidden: keep reading and translating, show only the on-screen labels
}
llm_pool = ThreadPoolExecutor(max_workers=1)
local_pool = ThreadPoolExecutor(max_workers=1)
llm_cache = {}
wake_event = threading.Event()     # re-read the screen now
explain_event = threading.Event()  # user pressed "지금 분석"


def update(**kw):
    with state_lock:
        state.update(kw)
        state["version"] += 1


def _translator_status(status):
    update(translator_status=status, translator_msg=STATUS_KO.get(status, status))


translator = LocalTranslator(on_status=_translator_status)


ENGINES = {"apple": "Apple", "google": "Google", "azure": "Azure", "deepl": "DeepL", "claude": "Claude"}
CHAR_ENGINES = tuple(usage.CHAR_PLANS)  # billed by characters, with a monthly free tier
hotkey_errors = {}  # combo -> why it couldn't be registered (set by desktop.py)
ui_actions = {}     # name -> callable, filled by desktop.py ("region", "full", "pause", "hide"); also reachable via POST /api/action
paid_cache = {}  # (engine, text) -> translation; paid engines are never asked twice


def friendly_error(e):
    msg = str(e)
    if "authentication" in msg.lower() or "api_key" in msg:
        return "Claude 로그인 정보가 없습니다 (터미널에서 `ant auth login` 또는 ANTHROPIC_API_KEY 설정)"
    return msg


def claude_budget():
    return float(config.get("claude_budget", 5.0))


def free_only(engine):
    return config.get(f"{engine}_free_only", True)


def engine_blocked(engine):
    """Why a paid engine can't be used right now ('' if it can)."""
    u = usage.snapshot(claude_budget())
    if engine in CHAR_ENGINES:
        name = ENGINES[engine]
        if not engines.has_key(engine):
            return f"{name} 키가 없어 Apple로 번역합니다"
        if free_only(engine) and u[f"{engine}_chars"] >= u[f"{engine}_limit"]:
            return f"{name} 한도({u[f'{engine}_limit']:,}자)에 도달해 Apple로 번역합니다"
    if engine == "claude" and u["claude_usd"] >= claude_budget():
        return f"Claude 월 예산 ${claude_budget():g}에 도달해 Apple로 번역합니다"
    return ""


DEFAULT_HOTKEYS = {"region": "ctrl+alt+r", "full": "ctrl+alt+f", "pause": "ctrl+alt+p", "hide": "ctrl+alt+h"}


def hotkey_config():
    return {**DEFAULT_HOTKEYS, **(config.get("hotkeys") or {})}


def set_paused(paused):
    update(paused=bool(paused))
    wake_event.set()


def toggle_pause():
    set_paused(not state["paused"])


def set_region(region):
    """Watch a new region. The region before it is kept, so full screen can be toggled back."""
    old = config.get("region")
    if old and old != region:
        config["prev_region"] = old
    config["region"] = region
    save_config()
    wake_event.set()
    update()


_monitors = {"at": 0.0, "list": []}


def region_is_full(region):
    """Is the region exactly one whole monitor? (monitor list cached for a few seconds)"""
    if not region:
        return False
    if time.time() - _monitors["at"] > 5:
        _monitors.update(at=time.time(), list=screen.monitors())
    keys = ("left", "top", "width", "height")
    return any(all(m[k] == region[k] for k in keys) for m in _monitors["list"])


def current_engine():
    return config.get("engine", "apple")


def engine_ready():
    return current_engine() != "apple" or translator.ready


def run_local_translate(text, block_texts, engine):
    """Translate each block with the chosen engine, falling back to Apple when it can't be used."""
    note = engine_blocked(engine) if engine != "apple" else ""
    used = "apple" if note else engine
    done = {}
    try:
        if used == "apple":
            for t in block_texts:
                done[t] = translator.translate(t)  # cached inside the translator
                update(block_tr={**state["block_tr"], **done})
        else:
            missing = [t for t in dict.fromkeys(block_texts) if (used, t) not in paid_cache]
            if missing and used in CHAR_ENGINES and free_only(used):
                u = usage.snapshot(claude_budget())
                limit = u[f"{used}_limit"]
                if u[f"{used}_chars"] + sum(len(t) for t in missing) > limit:
                    raise RuntimeError(f"이 화면을 번역하면 {ENGINES[used]} 한도({limit:,}자)를 넘습니다")
            if missing:
                for t, r in zip(missing, engines.TRANSLATORS[used](missing)):
                    paid_cache[(used, t)] = r
            done = {t: paid_cache[(used, t)] for t in block_texts}
    except Exception as e:
        traceback.print_exc()
        if used != "apple" and translator.ready:  # paid engine failed: still show something
            note = f"{friendly_error(e)} — Apple로 번역합니다"
            used = "apple"
            done = {t: translator.translate(t) for t in block_texts}
        else:
            update(translator_msg=f"{ENGINES[used]} 번역 실패: {e}", engine_note=str(e))
            return
    update(
        block_tr=done,
        local_translation="\n".join(done[t] for t in block_texts),
        local_text=text,
        engine_used=used,
        engine_note=note,
    )


def read_blocks(img, region):
    """OCR the region and group lines into blocks positioned in global screen points."""
    W, H = region["width"], region["height"]
    lines = [
        {"text": trim_noise(ln["text"]), "left": region["left"] + ln["x"] * W, "top": region["top"] + ln["y"] * H,
         "width": ln["w"] * W, "height": ln["h"] * H}
        for ln in screen.ocr_lines(img) if looks_japanese(trim_noise(ln["text"]), ln["conf"])
    ]
    blocks = screen.group_blocks(lines)
    for b in blocks:
        b["text"] = join_lines([ln["text"] for ln in b.pop("lines")])
        for k in ("left", "top", "width", "height"):
            b[k] = round(b[k])
    return blocks


def kanji_details(word):
    out = []
    for c in dict.fromkeys(word):
        if morph.has_kanji(c) and c != "々":
            info = dictionary.kanji(c)
            if info:
                out.append({"ch": c, **info})
    return out


def build_sentences(text):
    """Morphological analysis with vocabulary status attached."""
    out = []
    for sent in morph.split_sentences(text):
        groups = morph.analyze(sent)
        for g in groups:
            for t in g["tokens"]:
                content = t["pos"] in CONTENT_POS
                t["status"] = vocab.status(t["base"], t["base_reading"], t["kanji"]) if content else ""
                entry = dictionary.word(t["base"], t["base_reading"]) if content else None
                t["gloss"] = entry["gloss"] if entry else ""
                has_kanji = morph.has_kanji(t["base"])
                t["hanja_ko"] = dictionary.hanja_korean(t["base"], t["base_reading"]) if has_kanji else ""
                t["kanji_info"] = kanji_details(t["base"]) if has_kanji else []
        out.append(groups)
    return out


def run_explain(text, sentences):
    if text in llm_cache:
        update(analysis=llm_cache[text], analysis_text=text, analyzing=False, error="")
        return
    chunks = sorted({g["surface"] for s in sentences for g in s if g["conjugated"] and len(g["tokens"]) > 1})
    if usage.snapshot(claude_budget())["claude_usd"] >= claude_budget():
        update(error=f"Claude 월 예산 ${claude_budget():g}을 다 썼습니다 (상세 창 → 번역 엔진에서 조정)")
        return
    update(analyzing=True)
    try:
        result = llm.explain(text, chunks)
        llm_cache[text] = result
        update(analysis=result, analysis_text=text, analyzing=False, error="")
    except Exception as e:  # shown in the UI; keep monitoring
        traceback.print_exc()
        update(analyzing=False, error=f"Claude 분석 실패: {friendly_error(e)}")


def looks_japanese(line, conf=1.0):
    """Drop OCR noise, whatever its length (はい and 行く are real Japanese).

    Korean misreads are removed earlier by the Korean pass in screen.ocr_lines. What's left is
    UI text and icons read as kanji mixed with letters, digits and symbols, which has no kana
    and usually comes with low recognizer confidence."""
    chars = [c for c in line if not c.isspace()]
    if not chars:
        return False
    kana = sum(1 for c in chars if "\u3040" <= c <= "\u30ff" and c != "・")
    kanji = sum(1 for c in chars if morph.has_kanji(c))
    jp_ratio = (kana + kanji) / len(chars)
    if kana:
        return jp_ratio >= 0.5
    # kanji only (日本, 東京都, 日本語能力試験): no Latin letters or digits, and confidently read
    return (kanji >= 1 and jp_ratio >= 0.8 and conf >= 0.8
            and not any(c.isascii() and c.isalnum() for c in chars))


_KANA = re.compile(r"[\u3041-\u309f\u30a1-\u30fa\u30fc]")


def trim_noise(line):
    """Cut misread fragments (usually Korean glossed next to Japanese) off a line's ends:
    'q品： 明日また会いましょう。' -> '明日また会いましょう。', '…ですね。（2Td g香上.）' -> '…ですね。'"""
    m = re.match(r"^(.{1,6}?)[：:]\s*", line)
    if m and not all(morph.has_kanji(c) or _KANA.search(c) for c in m.group(1).strip()) and _KANA.search(line[m.end():]):
        line = line[m.end():]
    m = re.search(r"[。！？!?](?!.*[。！？!?])", line)
    if m and line[m.end():].strip() and not _KANA.search(line[m.end():]):
        line = line[:m.end()]
    return line.strip()


def join_lines(lines):
    """Join OCR lines; Japanese wraps without spaces."""
    text = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if text and not morph.has_japanese(text[-1]) and not morph.has_japanese(line[0]):
            text += " "
        text += line
    return text


def monitor_loop():
    last_fp = None
    last_text = None
    text_since = 0.0
    explained_text = None
    local_done = None
    with mss.MSS() as sct:
        while True:
            try:
                wake_event.wait(INTERVAL)
                woke = wake_event.is_set()
                wake_event.clear()
                forced = explain_event.is_set()
                explain_event.clear()
                region = config.get("region")
                if not Quartz.CGPreflightScreenCaptureAccess():
                    # without permission macOS returns only the wallpaper
                    update(status="no-permission")
                    time.sleep(1)
                    continue
                if state["paused"] or not region:
                    update(status="paused" if state["paused"] else "no-region")
                    continue
                img = screen.grab(sct, region)
                fp = screen.fingerprint(img)
                if screen.changed(fp, last_fp) or woke:
                    last_fp = fp
                    update(status="reading")
                    blocks = read_blocks(img, region)
                    text = "\n".join(b["text"] for b in blocks)
                    if text != last_text:
                        last_text = text
                        text_since = time.time()
                        sentences = []
                        for b in blocks:
                            b["s0"] = len(sentences)
                            sentences += build_sentences(b["text"])
                            b["s1"] = len(sentences)
                        update(text=text, sentences=sentences, blocks=blocks, selected=None)
                    else:  # same text, maybe moved (scrolling): keep sentence ranges, update boxes
                        for b, old in zip(blocks, state["blocks"]):
                            b["s0"], b["s1"] = old["s0"], old["s1"]
                        update(blocks=blocks)
                    update(status="watching")
                if (
                    last_text
                    and (last_text, current_engine()) != local_done
                    and engine_ready()
                    and time.time() - text_since >= LOCAL_STABLE_SECONDS
                ):
                    local_done = (last_text, current_engine())
                    local_pool.submit(run_local_translate, last_text, [b["text"] for b in state["blocks"]],
                                      current_engine())
                if forced and last_text:
                    explained_text = None
                if (
                    last_text
                    and last_text != explained_text
                    and (config.get("auto_explain") or forced)
                    and (time.time() - text_since >= STABLE_SECONDS or forced)
                ):
                    explained_text = last_text
                    llm_pool.submit(run_explain, last_text, state["sentences"])
            except Exception as e:
                traceback.print_exc()
                update(status="error", error=f"화면 읽기 실패: {e}")
                time.sleep(2)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        if url.path in ("/", "/overlay", "/labels", "/select"):
            name = {"/overlay": "overlay.html", "/labels": "labels.html", "/select": "select.html"}.get(url.path, "index.html")
            with open(os.path.join(HERE, "static", name), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if url.path == "/api/state":
            since = int(q.get("since", ["-1"])[0])
            # long-poll up to 10s for a change
            deadline = time.time() + 10
            while state["version"] == since and time.time() < deadline:
                time.sleep(0.15)
            with state_lock:
                snap = dict(state)
            snap["region"] = config.get("region")
            snap["auto_explain"] = config.get("auto_explain", False)
            snap["labels"] = config.get("labels", "tr")
            if snap["background"] and snap["labels"] == "off":
                snap["labels"] = "tr"  # the labels are the only place translations show in the background
            snap["engine"] = current_engine()
            snap["usage"] = usage.snapshot(claude_budget())
            snap["keys_set"] = {e: engines.has_key(e) for e in CHAR_ENGINES}
            snap["free_only"] = {e: free_only(e) for e in CHAR_ENGINES}
            snap["azure_region"] = engines.secret("azure_region")
            snap["deepl_plan"] = ("free" if engines.deepl_is_free() else "pro") if engines.has_key("deepl") else ""
            snap["region_full"] = region_is_full(snap["region"])
            snap["hotkeys"] = {k: hotkeys.label(v) for k, v in hotkey_config().items()}
            snap["hotkey_errors"] = hotkey_errors
            snap["vocab_counts"] = vocab.counts()
            snap["model"] = llm.MODEL
            return self._send(200, snap)
        if url.path == "/api/monitors":
            return self._send(200, screen.monitors())
        if url.path == "/api/screenshot":
            idx = int(q.get("monitor", ["1"])[0])
            return self._send(200, screen.grab_monitor_png(idx), "image/png")
        self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._body()
        if path == "/api/region":
            r = body.get("region")
            set_region({k: int(r[k]) for k in ("left", "top", "width", "height")} if r else None)
            return self._send(200, {"ok": True})
        if path == "/api/action":
            fn = ui_actions.get(body.get("name"))
            if fn:
                fn()
            return self._send(200 if fn else 404, {"ok": bool(fn)})
        if path == "/api/pause":
            set_paused(body.get("paused"))
            return self._send(200, {"ok": True})
        if path == "/api/auto":
            config["auto_explain"] = bool(body.get("auto_explain"))
            save_config()
            update()
            return self._send(200, {"ok": True})
        if path == "/api/engine":
            if body.get("engine") in ENGINES:
                config["engine"] = body["engine"]
                save_config()
                wake_event.set()
            update()
            return self._send(200, {"ok": True})
        if path == "/api/settings":
            keys = {k: body[k] for k in engines.SECRET_ENV if k in body}
            if keys:
                engines.set_secrets(keys)
            if "claude_budget" in body:
                config["claude_budget"] = max(0.0, float(body["claude_budget"]))
            for e, on in (body.get("free_only") or {}).items():
                if e in CHAR_ENGINES:
                    config[f"{e}_free_only"] = bool(on)
            save_config()
            wake_event.set()
            update()
            return self._send(200, {"ok": True})
        if path == "/api/labels":
            config["labels"] = body.get("mode", "tr")
            save_config()
            update()
            return self._send(200, {"ok": True})
        if path == "/api/open_privacy":
            subprocess.Popen(["open", PRIVACY_URL])
            return self._send(200, {"ok": True})
        if path == "/api/restart":
            app_path = os.environ.get("TM_APP")
            if app_path:  # relaunch the .app once we're gone
                subprocess.Popen(["/bin/sh", "-c", 'sleep 1; open "$0"', app_path], start_new_session=True)
            threading.Thread(target=lambda: (time.sleep(0.2), os._exit(0)), daemon=True).start()
            return self._send(200, {"ok": bool(app_path)})
        if path == "/api/select":
            update(selected=body.get("selected"))
            return self._send(200, {"ok": True})
        if path == "/api/explain":
            explain_event.set()
            wake_event.set()
            return self._send(200, {"ok": True})
        if path == "/api/vocab":
            vocab.set_status(body["base"], body["base_reading"], body["state"])
            update(sentences=build_sentences(state["text"]) if state["text"] else [])
            return self._send(200, {"ok": True})
        if path == "/api/vocab/import":
            added = vocab.import_words(body.get("text", ""))
            update(sentences=build_sentences(state["text"]) if state["text"] else [])
            return self._send(200, {"added": added})
        self._send(404, {"error": "not found"})


def start_backend():
    """Start the screen monitor and the local HTTP server; return the server."""
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    translator.start()
    threading.Thread(target=monitor_loop, daemon=True).start()
    return server


def main():
    server = start_backend()
    url = f"http://{HOST}:{PORT}"
    print(f"Translate Monitor 실행 중: {url}  (종료: Ctrl+C)")
    if not os.environ.get("TM_NO_BROWSER"):
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
