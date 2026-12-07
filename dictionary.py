"""Offline lookups in data/dict.sqlite (built by build_dicts.py)."""
import os
import sqlite3
import threading
from functools import lru_cache

from morph import to_hira

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "dict.sqlite")
_local = threading.local()


def available():
    return os.path.exists(DB)


def _db():
    if not hasattr(_local, "db"):
        _local.db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True) if available() else None
    return _local.db


@lru_cache(maxsize=8192)
def kanji(ch):
    db = _db()
    row = db and db.execute("SELECT ko, onyomi, kunyomi, meaning, jlpt FROM kanji WHERE ch=?", (ch,)).fetchone()
    if not row:
        return None
    ko, on, kun, meaning, jlpt = row
    return {"ko": ko, "on": on, "kun": kun, "meaning": meaning, "jlpt": jlpt}


@lru_cache(maxsize=16384)
def word(base, reading):
    """Best JMdict entry for a word: exact spelling+reading, then spelling, then reading."""
    db = _db()
    if not db:
        return None
    q = "SELECT gloss, pos FROM words WHERE k=? {} ORDER BY common DESC, seq LIMIT 1"
    row = (db.execute(q.format("AND reading=?"), (base, reading)).fetchone()
           or db.execute(q.format(""), (base,)).fetchone())
    if not row and reading and reading != base:
        row = db.execute(q.format(""), (reading,)).fetchone()
    return {"gloss": row[0], "pos": row[1]} if row else None


# ---- Korean hanja reading of on'yomi compounds (簡単 -> 간단) ----

_VOICED = dict(zip("かきくけこさしすせそたちつてとはひふへほ", "がぎぐげござじずぜぞだぢづでどばびぶべぼ"))
_HALF = dict(zip("はひふへほ", "ぱぴぷぺぽ"))


def _variants(on):
    """Sound changes an on'yomi undergoes inside compounds (rendaku, gemination)."""
    v = {on}
    if on and on[0] in _VOICED:
        v.add(_VOICED[on[0]] + on[1:])
    if on and on[0] in _HALF:
        v.add(_HALF[on[0]] + on[1:])
    for x in list(v):
        if len(x) > 1 and x[-1] in "つくちき":
            v.add(x[:-1] + "っ")
    return v


def _initial_law(s):
    """두음법칙: 料理 료리 -> 요리, 女子 녀자 -> 여자, 来日 래일 -> 내일."""
    if not s:
        return s
    code = ord(s[0]) - 0xAC00
    if not 0 <= code < 11172:
        return s
    ini, med, fin = code // 588, (code % 588) // 28, code % 28
    iotized = med in (2, 6, 7, 12, 17, 20)  # ㅑ ㅕ ㅖ ㅛ ㅠ ㅣ
    if ini == 5:  # ㄹ
        ini = 11 if iotized else 2
    elif ini == 2 and iotized:  # ㄴ
        ini = 11
    return chr(0xAC00 + ini * 588 + med * 28 + fin) + s[1:]


@lru_cache(maxsize=8192)
def hanja_korean(surface, reading):
    """Korean reading if the word is read with on'yomi throughout, else ''."""
    chars = list(surface)
    if not chars or len(chars) > 6:
        return ""
    infos = []
    for c in chars:
        if c == "々" and infos:
            infos.append(infos[-1])
            continue
        k = kanji(c)
        if not k or not k["ko"] or not k["on"]:
            return ""
        infos.append(k)

    def match(i, pos):
        if i == len(infos):
            return pos == len(reading)
        for on in infos[i]["on"].split(","):
            for v in _variants(to_hira(on)):
                if reading.startswith(v, pos) and match(i + 1, pos + len(v)):
                    return True
        return False

    if not match(0, 0):
        return ""
    return _initial_law("".join(k["ko"].split(",")[0] for k in infos))
