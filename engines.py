"""Paid translation engines: Google Cloud Translation (Basic v2), Azure Translator, DeepL and Claude."""
import json
import os
import urllib.error
import urllib.request

import llm
import usage

SECRETS = os.path.expanduser("~/Library/Application Support/TranslateMonitor/secrets.json")
GOOGLE_URL = "https://translation.googleapis.com/language/translate/v2"
AZURE_URL = "https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&from=ja&to=ko"
DEEPL_FREE_URL = "https://api-free.deepl.com/v2/translate"
DEEPL_PRO_URL = "https://api.deepl.com/v2/translate"

# secret name -> environment variable that overrides it
SECRET_ENV = {
    "google_api_key": "GOOGLE_TRANSLATE_API_KEY",
    "azure_key": "AZURE_TRANSLATOR_KEY",
    "azure_region": "AZURE_TRANSLATOR_REGION",
    "deepl_key": "DEEPL_API_KEY",
}
# what each engine needs before it can be used
REQUIRED = {"google": "google_api_key", "azure": "azure_key", "deepl": "deepl_key"}


# ---- secrets (API keys), readable only by the user ----

def _load_secrets():
    try:
        with open(SECRETS, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def secret(name):
    return os.environ.get(SECRET_ENV[name]) or _load_secrets().get(name, "")


def set_secrets(values):
    """values: {secret name: value}; unknown names are ignored."""
    os.makedirs(os.path.dirname(SECRETS), exist_ok=True)
    data = _load_secrets()
    data.update({k: str(v).strip() for k, v in values.items() if k in SECRET_ENV})
    fd = os.open(SECRETS, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f)


def has_key(engine):
    return bool(secret(REQUIRED[engine]))


def deepl_is_free():
    return secret("deepl_key").endswith(":fx")  # DeepL API Free keys end in ":fx"


def _post(url, body, headers, name):
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json; charset=utf-8", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e)
            msg = err.get("message") or err["error"]["message"]
        except Exception:
            msg = str(e)
        raise RuntimeError(f"{name} 번역 오류 ({e.code}): {msg}") from None


def _chunks(texts, n):
    for i in range(0, len(texts), n):
        yield texts[i:i + n]


# ---- Google ----

def google_translate(texts):
    key = secret("google_api_key")
    if not key:
        raise RuntimeError("Google API 키가 없습니다 (상세 창 → 번역 엔진에서 입력)")
    data = _post(f"{GOOGLE_URL}?key={key}", {"q": texts, "source": "ja", "target": "ko", "format": "text"}, {}, "Google")
    usage.add_chars("google", sum(len(t) for t in texts))  # billed on characters sent
    return [t["translatedText"] for t in data["data"]["translations"]]


# ---- Azure Translator ----

def azure_translate(texts):
    key = secret("azure_key")
    if not key:
        raise RuntimeError("Azure 키가 없습니다 (상세 창 → 번역 엔진에서 입력)")
    headers = {"Ocp-Apim-Subscription-Key": key}
    region = secret("azure_region")
    if region:  # needed for regional and multi-service resources
        headers["Ocp-Apim-Subscription-Region"] = region
    out = []
    for part in _chunks(texts, 100):
        data = _post(AZURE_URL, [{"Text": t} for t in part], headers, "Azure")
        usage.add_chars("azure", sum(len(t) for t in part))
        out += [d["translations"][0]["text"] for d in data]
    return out


# ---- DeepL ----

def deepl_translate(texts):
    key = secret("deepl_key")
    if not key:
        raise RuntimeError("DeepL 키가 없습니다 (상세 창 → 번역 엔진에서 입력)")
    url = DEEPL_FREE_URL if deepl_is_free() else DEEPL_PRO_URL
    out = []
    for part in _chunks(texts, 50):  # DeepL takes at most 50 texts per request
        try:
            data = _post(url, {"text": part, "source_lang": "JA", "target_lang": "KO"},
                         {"Authorization": f"DeepL-Auth-Key {key}"}, "DeepL")
        except RuntimeError as e:
            if "(456)" in str(e):
                raise RuntimeError("DeepL 이번 달 한도를 모두 썼습니다") from None
            raise
        usage.add_chars("deepl", sum(len(t) for t in part))
        out += [t["text"] for t in data["translations"]]
    return out


# ---- Claude ----

CLAUDE_SYSTEM = """화면 OCR로 읽은 일본어 조각들을 자연스러운 한국어로 번역합니다.
입력은 JSON 배열이고, 같은 순서·같은 개수의 번역 배열을 돌려주세요.
OCR 오인식이 문맥상 명백하면 바로잡아 번역하고, 설명은 붙이지 마세요."""

CLAUDE_SCHEMA = {
    "type": "object",
    "properties": {"translations": {"type": "array", "items": {"type": "string"}}},
    "required": ["translations"],
    "additionalProperties": False,
}


def claude_translate(texts):
    resp = llm.client().beta.messages.create(
        model=llm.MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=CLAUDE_SYSTEM,
        messages=[{"role": "user", "content": json.dumps(texts, ensure_ascii=False)}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": CLAUDE_SCHEMA}},
    )
    usage.add_claude(resp.model, resp.usage)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude가 번역을 거절했습니다")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Claude 응답이 잘렸습니다")
    out = json.loads(next(b.text for b in resp.content if b.type == "text"))["translations"]
    if len(out) != len(texts):
        raise RuntimeError("Claude 번역 개수가 맞지 않습니다")
    return out


TRANSLATORS = {
    "google": google_translate,
    "azure": azure_translate,
    "deepl": deepl_translate,
    "claude": claude_translate,
}
