"""Offline Japanese morphological analysis (fugashi + UniDic).

Produces "word groups": a content word plus the auxiliaries/endings that
conjugate it, e.g. 食べられなかった = 食べる + られる + ない + た.
"""
import re

from fugashi import Tagger

_tagger = Tagger()

KANJI_RE = re.compile(r"[㐀-鿿豈-﫿々〆ヶ]")
JP_RE = re.compile(r"[぀-ヿ㐀-鿿豈-﫿々]")

POS_KO = {
    "名詞": "명사", "代名詞": "대명사", "動詞": "동사", "形容詞": "い형용사",
    "形状詞": "な형용사", "副詞": "부사", "連体詞": "연체사", "接続詞": "접속사",
    "感動詞": "감동사", "助詞": "조사", "助動詞": "조동사", "接頭辞": "접두사",
    "接尾辞": "접미사", "記号": "기호", "補助記号": "기호", "空白": "공백",
}

FORM_KO = {
    "未然形": "미연형(ない·れる 등이 붙는 형태)",
    "連用形": "연용형(ます·て·た 등이 붙는 형태)",
    "終止形": "종지형(문장을 끝내는 기본형)",
    "連体形": "연체형(명사를 꾸미는 형태)",
    "仮定形": "가정형(ば가 붙는 형태)",
    "命令形": "명령형",
    "意志推量形": "의지·추량형(う/よう)",
    "語幹": "어간",
}

# Meaning of common auxiliaries / endings, keyed by base form.
AUX_KO = {
    "れる": "수동·가능·존경", "られる": "수동·가능·존경",
    "せる": "사역(~하게 하다)", "させる": "사역(~하게 하다)",
    "ない": "부정(~하지 않다)", "ぬ": "부정(문어)", "ん": "부정(구어)",
    "た": "과거·완료", "だ": "단정(~이다)", "です": "정중한 단정(~입니다)",
    "ます": "정중(~합니다)", "たい": "희망(~하고 싶다)", "たがる": "제3자의 희망",
    "う": "의지·권유·추측", "よう": "의지·권유·추측",
    "らしい": "추정(~인 것 같다)", "まい": "부정 의지·부정 추측",
    "そう": "양태/전문(~할 것 같다, ~라고 한다)", "べし": "당위(~해야 한다)",
    "て": "연결(~하고, ~해서)", "で": "연결(~하고, ~해서)",
    "ば": "가정(~하면)", "ちゃ": "~해서는(ては 축약)", "じゃ": "~해서는(では 축약)",
    "いる": "진행·상태(~하고 있다)", "ある": "결과 상태(~되어 있다)",
    "しまう": "완료·유감(~해 버리다)", "おく": "준비(~해 두다)",
    "くる": "변화·접근(~해 오다)", "いく": "변화·진행(~해 가다)",
    "みる": "시도(~해 보다)", "くれる": "수혜(~해 주다, 나에게)",
    "もらう": "수혜(~해 받다)", "あげる": "수혜(~해 주다, 남에게)",
    "やる": "수혜(~해 주다)", "ちゃう": "완료·유감(てしまう 축약)",
    "じゃう": "완료·유감(でしまう 축약)", "とく": "준비(ておく 축약)",
}

_CONNECTIVE = {"て", "で", "ば", "ちゃ", "じゃ"}


def to_hira(s):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in s or "")


def has_kanji(s):
    return bool(KANJI_RE.search(s or ""))


def has_japanese(s):
    return bool(JP_RE.search(s or ""))


def _clean_lemma(lemma, orth_base, surface):
    base = orth_base if orth_base and orth_base != "*" else lemma
    if not base or base == "*":
        base = surface
    return base.split("-")[0]


def ruby_parts(surface, reading):
    """Split a word into [(text, furigana_or_empty)] so kana stays bare.

    食べ/たべ -> [("食", "た"), ("べ", "")];  取り扱い -> [("取","と"),("り",""),("扱","あつか"),("い","")]
    """
    if not has_kanji(surface) or not reading:
        return [(surface, "")]
    runs = re.findall(r"[\u3400-\u9fff\uf900-\ufaff々〆ヶ]+|[^\u3400-\u9fff\uf900-\ufaff々〆ヶ]+", surface)
    pattern = "".join("(.+?)" if has_kanji(r) else "(" + re.escape(to_hira(r)) + ")" for r in runs)
    m = re.fullmatch(pattern, reading)
    if not m:
        return [(surface, reading)]
    return [(r, m.group(i + 1) if has_kanji(r) else "") for i, r in enumerate(runs)]


def _aux_ko(base, surface, pos1):
    if pos1 not in ("助動詞", "助詞", "動詞", "形容詞"):
        return ""
    if base == "だ" and surface == "な":
        return "な형용사·명사 수식형(~한)"
    if base == "だ" and surface == "に":
        return "부사형(~하게)"
    return AUX_KO.get(base, "")


def _token(w):
    f = w.feature
    pos1 = f.pos1 or ""
    pos2 = f.pos2 or ""
    base = _clean_lemma(f.lemma, f.orthBase, w.surface)
    reading = to_hira(f.kana if f.kana and f.kana != "*" else w.surface)
    base_reading = to_hira(f.kanaBase if f.kanaBase and f.kanaBase != "*" else reading)
    ctype = f.cType if f.cType and f.cType != "*" else ""
    cform = f.cForm if f.cForm and f.cForm != "*" else ""
    form_key = cform.split("-")[0] if cform else ""
    return {
        "surface": w.surface,
        "space": bool(w.white_space),
        "base": base,
        "reading": reading,
        "base_reading": base_reading,
        "pos": pos1,
        "pos2": pos2,
        "pos_ko": POS_KO.get(pos1, pos1),
        "ctype": ctype,
        "cform": cform,
        "cform_ko": FORM_KO.get(form_key, cform),
        "aux_ko": _aux_ko(base, w.surface, pos1),
        "kanji": has_kanji(w.surface),
        "ruby": ruby_parts(w.surface, reading),
    }


def _attaches(tok, prev):
    """Whether tok continues the conjugation chain started by prev."""
    if prev is None or prev["pos"] in ("補助記号", "記号", "助詞") and prev["surface"] not in _CONNECTIVE:
        return False
    p = tok["pos"]
    if p == "助動詞":
        return True
    if p == "接尾辞" and prev["pos"] in ("名詞", "動詞", "形容詞", "形状詞"):
        return True
    if p == "助詞" and tok["pos2"] == "接続助詞" and tok["surface"] in _CONNECTIVE:
        return prev["pos"] in ("動詞", "形容詞", "助動詞")
    # auxiliary verbs after て/で: 食べている, 読んでしまう
    if p in ("動詞", "形容詞") and tok["pos2"] == "非自立可能" and prev["surface"] in ("て", "で"):
        return True
    return False


def analyze(text):
    """Return list of word groups for the given text."""
    groups = []
    prev = None
    for w in _tagger(text):
        tok = _token(w)
        if groups and not tok["space"] and _attaches(tok, prev):
            groups[-1]["tokens"].append(tok)
        else:
            groups.append({"tokens": [tok]})
        prev = tok
    for g in groups:
        toks = g["tokens"]
        g["surface"] = "".join(t["surface"] for t in toks)
        g["head"] = toks[0]
        g["conjugated"] = len(toks) > 1 or (toks[0]["cform"] and not toks[0]["cform"].startswith("終止形"))
    return groups


def split_sentences(text):
    parts = re.split(r"(?<=[。！？!?])", text)
    return [p for p in (s.strip() for s in parts) if p]
