"""Download free dictionaries and build data/dict.sqlite (run once, ~1 minute).

- KANJIDIC2 (EDRDG, CC BY-SA 4.0): per-kanji Korean reading (한자음), on/kun readings, English meanings
- JMdict via jmdict-simplified (EDRDG, CC BY-SA 4.0): word -> readings + English glosses
"""
import gzip
import io
import json
import os
import sqlite3
import tarfile
import urllib.request
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
DB = os.path.join(DATA, "dict.sqlite")
KANJIDIC_URL = "https://www.edrdg.org/kanjidic/kanjidic2.xml.gz"
JMDICT_API = "https://api.github.com/repos/scriptin/jmdict-simplified/releases/latest"
UA = {"User-Agent": "translate-monitor-dict-builder"}


def fetch(url):
    print("다운로드:", url)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
        return r.read()


def build_kanji(db):
    root = ET.fromstring(gzip.decompress(fetch(KANJIDIC_URL)))
    rows = []
    for ch in root.iter("character"):
        lit = ch.findtext("literal")
        rm = ch.find("reading_meaning")
        ko, on, kun, mean = [], [], [], []
        if rm is not None:
            for r in rm.iter("reading"):
                t = r.get("r_type")
                if t == "korean_h":
                    ko.append(r.text)
                elif t == "ja_on":
                    on.append(r.text)
                elif t == "ja_kun":
                    kun.append(r.text)
            for m in rm.iter("meaning"):
                if m.get("m_lang") is None:
                    mean.append(m.text)
        grade = ch.findtext("misc/grade")
        jlpt = ch.findtext("misc/jlpt")
        rows.append((lit, ",".join(ko), ",".join(on), ",".join(kun), "; ".join(mean[:4]),
                     int(grade) if grade else None, int(jlpt) if jlpt else None))
    db.execute("CREATE TABLE kanji (ch TEXT PRIMARY KEY, ko TEXT, onyomi TEXT, kunyomi TEXT, meaning TEXT, grade INT, jlpt INT)")
    db.executemany("INSERT OR REPLACE INTO kanji VALUES (?,?,?,?,?,?,?)", rows)
    print(f"한자 {len(rows)}자")


def build_words(db):
    rel = json.loads(fetch(JMDICT_API))
    url = next(a["browser_download_url"] for a in rel["assets"]
               if a["name"].startswith("jmdict-eng-") and "common" not in a["name"] and a["name"].endswith(".json.tgz"))
    with tarfile.open(fileobj=io.BytesIO(fetch(url)), mode="r:gz") as tar:
        member = next(m for m in tar.getmembers() if m.name.endswith(".json"))
        data = json.load(tar.extractfile(member))
    db.execute("CREATE TABLE words (k TEXT, reading TEXT, gloss TEXT, pos TEXT, common INT, seq INT)")
    rows = []
    for e in data["words"]:
        kana = [k["text"] for k in e["kana"]]
        glosses = []
        pos = ""
        for s in e["sense"][:3]:
            g = ", ".join(x["text"] for x in s["gloss"][:3])
            if g:
                glosses.append(g)
            if not pos and s.get("partOfSpeech"):
                pos = ",".join(s["partOfSpeech"])
        gloss = " / ".join(glosses)
        common = int(any(k.get("common") for k in e["kanji"] + e["kana"]))
        for k in e["kanji"]:
            for r in kana[:2]:
                rows.append((k["text"], r, gloss, pos, common, int(e["id"])))
        for r in kana:
            rows.append((r, r, gloss, pos, common, int(e["id"])))
    db.executemany("INSERT INTO words VALUES (?,?,?,?,?,?)", rows)
    db.execute("CREATE INDEX words_k ON words (k)")
    print(f"단어 항목 {len(data['words'])}개")


def main():
    os.makedirs(DATA, exist_ok=True)
    tmp = DB + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    db = sqlite3.connect(tmp)
    build_kanji(db)
    build_words(db)
    db.commit()
    db.close()
    os.replace(tmp, DB)
    print("완료:", DB, f"({os.path.getsize(DB) // 1024 // 1024} MB)")


if __name__ == "__main__":
    main()
