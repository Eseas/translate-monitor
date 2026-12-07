"""Personal vocabulary: which words you know by sound (kana) and which you can read in kanji."""
import json
import os
import re
import threading

from morph import analyze, to_hira

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vocab.json")
_lock = threading.Lock()


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            d = json.load(f)
        return {"sound": set(d.get("sound", [])), "kanji": set(d.get("kanji", []))}
    except FileNotFoundError:
        return {"sound": set(), "kanji": set()}


_data = _load()


def _save():
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({k: sorted(v) for k, v in _data.items()}, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def status(base, base_reading, has_kanji):
    """new | sound (know the word by its kana, kanji unfamiliar) | known."""
    with _lock:
        if has_kanji and base in _data["kanji"]:
            return "known"
        if base_reading in _data["sound"] or base in _data["sound"]:
            return "sound" if has_kanji else "known"
        return "new"


def set_status(base, base_reading, state):
    with _lock:
        _data["kanji"].discard(base)
        _data["sound"].discard(base_reading)
        if state in ("sound", "known"):
            _data["sound"].add(base_reading)
        if state == "known":
            _data["kanji"].add(base)
        _save()


def import_words(text):
    """Add words (one per line / space separated) as known-by-sound.

    Kana words are stored as-is; words written with kanji are stored as known in kanji too.
    """
    added = 0
    with _lock:
        for w in re.split(r"[\s,、，]+", text):
            w = w.strip()
            if not w:
                continue
            groups = analyze(w)
            if len(groups) == 1:
                head = groups[0]["head"]
                reading = head["base_reading"]
                if head["kanji"]:
                    _data["kanji"].add(head["base"])
            else:
                reading = to_hira(w)
            if reading not in _data["sound"]:
                added += 1
            _data["sound"].add(reading)
        _save()
    return added


def counts():
    with _lock:
        return {k: len(v) for k, v in _data.items()}
