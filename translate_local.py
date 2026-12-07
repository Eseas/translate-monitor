"""Client for translator/tm-translate (Apple on-device Japanese -> Korean translation)."""
import json
import os
import subprocess
import threading
from concurrent.futures import Future

HERE = os.path.dirname(os.path.abspath(__file__))
BINARY = os.path.join(HERE, "translator", "tm-translate")

STATUS_KO = {
    "starting": "번역기 시작 중",
    "ready": "Apple 번역 준비됨",
    "downloading": "번역 모델 다운로드 필요 — 뜬 창에서 ‘다운로드’를 누르세요",
    "unsupported": "이 Mac에서 일본어→한국어 번역을 지원하지 않습니다",
    "missing": "번역기 미설치 (./build_app.sh 실행 필요)",
    "error": "번역기 오류",
}


class LocalTranslator:
    def __init__(self, on_status=None):
        self.status = "missing"
        self.error = ""
        self._on_status = on_status or (lambda s: None)
        self._proc = None
        self._lock = threading.Lock()
        self._pending = {}
        self._next_id = 0
        self._cache = {}

    def start(self):
        if not os.access(BINARY, os.X_OK):
            self._set("missing")
            return
        self._set("starting")
        self._proc = subprocess.Popen(
            [BINARY], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _set(self, status, error=""):
        self.status, self.error = status, error
        self._on_status(status)

    def _read(self):
        for line in self._proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "status" in msg:
                self._set(msg["status"], msg.get("error", ""))
                continue
            fut = self._pending.pop(msg.get("id"), None)
            if fut is None:
                continue
            if "text" in msg:
                fut.set_result(msg["text"])
            else:
                fut.set_exception(RuntimeError(msg.get("error", "번역 실패")))
        self._set("error", "번역기 프로세스가 종료되었습니다")
        for fut in self._pending.values():
            fut.set_exception(RuntimeError("번역기 종료"))
        self._pending.clear()

    @property
    def ready(self):
        return self.status == "ready"

    def translate(self, text, timeout=30):
        if text in self._cache:
            return self._cache[text]
        if not self.ready:
            raise RuntimeError(STATUS_KO.get(self.status, self.status))
        fut = Future()
        with self._lock:
            self._next_id += 1
            rid = self._next_id
            self._pending[rid] = fut
            self._proc.stdin.write(json.dumps({"id": rid, "text": text}, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        result = fut.result(timeout=timeout)
        self._cache[text] = result
        return result
