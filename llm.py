"""Translation + grammar/kanji explanation via the Claude API."""
import json
import os

import anthropic

import usage

MODEL = os.environ.get("TM_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("TM_EFFORT", "low")

SYSTEM = """당신은 한국어 화자를 위한 일본어 학습 도우미입니다.
화면 OCR로 읽은 일본어 텍스트를 받습니다. OCR이라 줄바꿈이 문장 중간에 있거나 글자가 일부 틀렸을 수 있으니, 문맥상 명백한 오인식은 바로잡아 해석하세요.
일본어가 아닌 UI 문자열(메뉴, 버튼 등 의미 없는 조각)은 무시해도 됩니다.

출력 규칙 (모두 한국어로):
- translation: 자연스러운 한국어 번역. 원문의 문장/줄 구분을 대략 유지.
- grammar: 입력의 "활용 덩어리" 목록 중 학습에 의미 있는 것과, 그 밖의 중요한 문형(~なければならない, ~ようにする 등)을 설명.
  phrase는 원문에 나온 그대로, base는 사전형, breakdown은 "食べる(먹다) + られる(가능) + ない(부정) + た(과거)" 형식,
  explanation은 이 문맥에서 어떤 뉘앙스인지 1~2문장.
- words: 한자가 들어간 내용어(명사·동사·형용사·부사)만. reading은 사전형의 히라가나 읽기,
  hanja_ko는 그 단어를 한국 한자음으로 읽은 것과 대응 한국어 단어가 있으면 함께 (예: "간단(簡單)"), 없으면 빈 문자열.
  고유어 훈독 단어(食べる 등)는 hanja_ko를 빈 문자열로.
- kanji: words에 나온 한자 각각 1회씩. hun_eum은 한국식 훈음(예: "대쪽 간"), traditional은 한국에서 쓰는 정자가 다르면 그 글자(単→單), 같으면 빈 문자열,
  on은 대표 음독(가타카나), kun은 대표 훈독(히라가나), tip은 이 한자를 기억하는 짧은 요령(한국 한자음과의 대응 등) 한 문장.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "translation": {"type": "string"},
        "grammar": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "phrase": {"type": "string"},
                    "base": {"type": "string"},
                    "breakdown": {"type": "string"},
                    "explanation": {"type": "string"},
                },
                "required": ["phrase", "base", "breakdown", "explanation"],
                "additionalProperties": False,
            },
        },
        "words": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "word": {"type": "string"},
                    "reading": {"type": "string"},
                    "meaning": {"type": "string"},
                    "hanja_ko": {"type": "string"},
                },
                "required": ["word", "reading", "meaning", "hanja_ko"],
                "additionalProperties": False,
            },
        },
        "kanji": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "char": {"type": "string"},
                    "hun_eum": {"type": "string"},
                    "traditional": {"type": "string"},
                    "on": {"type": "string"},
                    "kun": {"type": "string"},
                    "tip": {"type": "string"},
                },
                "required": ["char", "hun_eum", "traditional", "on", "kun", "tip"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["translation", "grammar", "words", "kanji"],
    "additionalProperties": False,
}

_client = None


def client():
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def explain(text, chunks):
    """text: OCR text. chunks: conjugated word groups from morph, e.g. ["食べられなかった", ...]."""
    user = f"<ocr_text>\n{text}\n</ocr_text>\n\n활용 덩어리(형태소 분석 결과): {json.dumps(chunks, ensure_ascii=False)}"
    resp = client().beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        system=SYSTEM,
        messages=[{"role": "user", "content": user}],
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}},
    )
    usage.add_claude(resp.model, resp.usage)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude가 이 텍스트 분석을 거절했습니다.")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("응답이 너무 길어 잘렸습니다. 영역을 더 작게 잡아주세요.")
    text_out = next(b.text for b in resp.content if b.type == "text")
    return json.loads(text_out)
