"""Build data/dictionary.db from kaikki.org's German Wiktionary extract.

    python scripts/build_dictionary.py            # downloads the data first if needed (~100 MB)

The data comes from English Wiktionary via kaikki.org (CC BY-SA 4.0). Neither the download
nor the built database is committed; everyone builds their own copy with this script.
"""

import argparse
import gzip
import json
import re
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw" / "kaikki-German.jsonl.gz"
DB = ROOT / "data" / "dictionary.db"
URL = "https://kaikki.org/dictionary/German/kaikki.org-dictionary-German.jsonl.gz"

KEEP_POS = {"noun", "verb", "adj", "adv", "prep", "conj", "pron", "det", "article", "num",
            "particle", "intj", "phrase", "prep_phrase", "contraction", "postp", "circumpos"}
GENDER_TAGS = {"masculine": "m", "feminine": "f", "neuter": "n"}
SKIP_FORM_TAGS = {"table-tags", "inflection-template", "class", "auxiliary", "romanization"}
SKIP_CATEGORY = re.compile(r"German|entries|Pages|terms|Requests|Rhymes|with |links|Entries|Terms|IPA|"
                           r"Quotation|lemmas|forms|Translation|usage|derived|Kenning|Middle|Old ")


def download() -> None:
    RAW.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {URL} (about 100 MB)…")
    tmp = RAW.with_suffix(".part")
    with urllib.request.urlopen(URL) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while chunk := r.read(1 << 20):
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done * 100 // total}%", end="", flush=True)
    tmp.rename(RAW)
    print("\n  done")


def first(forms: list, *want: str, exclude: tuple = ()) -> list[str]:
    """Head forms (not the big inflection tables) having all `want` tags."""
    out = []
    for f in forms:
        tags = set(f.get("tags") or [])
        if f.get("source") or not set(want) <= tags or tags & set(exclude):
            continue
        if f["form"] not in out and f["form"] != "-":
            out.append(f["form"])
    return out


def genders(d: dict) -> str:
    found = []
    for s in d.get("senses") or []:
        for t in s.get("tags") or []:
            g = GENDER_TAGS.get(t)
            if g and g not in found:
                found.append(g)
    if not found:  # fall back to the headword line, e.g. "Haus n (strong, …)"
        exp = ((d.get("head_templates") or [{}])[0].get("expansion") or "")
        m = re.match(r"^\S+(?: \S+)? ((?:[mfn](?: or |, | ))*[mfn])\b", exp)
        if m:
            found = [g for g in re.findall(r"\b[mfn]\b", m.group(1)) if g]
    return "".join(dict.fromkeys(found))


def topics(d: dict) -> list[str]:
    out = []
    for s in d.get("senses") or []:
        for c in s.get("categories") or []:
            name = c.get("name") if isinstance(c, dict) else c
            if name and not SKIP_CATEGORY.search(name) and len(name) < 40 and name not in out:
                out.append(name)
    return out[:8]


def glosses(d: dict) -> list[str]:
    good, rare = [], []
    for s in d.get("senses") or []:
        if s.get("form_of") or not s.get("glosses"):
            continue
        g = s["glosses"][-1]
        tags = set(s.get("tags") or [])
        (rare if tags & {"obsolete", "archaic", "dated", "rare"} else good).append(g)
    return (good + rare)[:5]


def build() -> None:
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    con.executescript("""
        CREATE TABLE entries (
            id INTEGER PRIMARY KEY, word TEXT NOT NULL, pos TEXT NOT NULL,
            gender TEXT, genitive TEXT, plural TEXT,
            present3 TEXT, past TEXT, participle TEXT, aux TEXT, separable INTEGER,
            comparative TEXT, superlative TEXT,
            glosses TEXT, topics TEXT
        );
        -- inflected form -> entry (from the entry's own tables)
        CREATE TABLE forms (form TEXT NOT NULL, entry_id INTEGER NOT NULL, tags TEXT);
        -- inflected form pages ("Häusern: dative plural of Haus") -> lemma word
        CREATE TABLE form_of (form TEXT NOT NULL, lemma TEXT NOT NULL, pos TEXT, description TEXT);
    """)
    t0 = time.time()
    n = kept = 0
    entries, forms, links = [], [], []
    with gzip.open(RAW, "rt", encoding="utf-8") as fh:
        for line in fh:
            n += 1
            d = json.loads(line)
            pos = d.get("pos")
            if pos not in KEEP_POS or d.get("lang_code") not in (None, "de"):
                continue
            word = d.get("word") or ""
            senses = d.get("senses") or []
            lemma_senses = [s for s in senses if not s.get("form_of")]
            for s in senses:
                for fo in s.get("form_of") or []:
                    if fo.get("word"):
                        links.append((word, fo["word"], pos, (s.get("glosses") or [""])[0][:200]))
            if not lemma_senses:
                continue
            f = d.get("forms") or []
            present3 = first(f, "present", "singular", "third-person")
            past = first(f, "past", exclude=("participle",))
            entries.append((
                word, pos,
                genders(d) if pos == "noun" else None,
                (first(f, "genitive") or [None])[0] if pos == "noun" else None,
                ", ".join(first(f, "plural")) or None if pos == "noun" else None,
                present3[0] if present3 else None,
                past[0] if past else None,
                ", ".join(first(f, "participle", "past")) or None,
                ", ".join(first(f, "auxiliary")) or None,
                1 if pos == "verb" and present3 and " " in present3[0] else 0,
                (first(f, "comparative") or [None])[0],
                (first(f, "superlative") or [None])[0],
                json.dumps(glosses(d), ensure_ascii=False),
                json.dumps(topics(d), ensure_ascii=False),
            ))
            kept += 1
            eid = kept
            seen = {word}
            for x in f:
                if pos == "adj" and x.get("source"):
                    continue  # adjective declension tables are huge; form_of pages already map those forms
                tags = set(x.get("tags") or [])
                form = x.get("form") or ""
                if not form or tags & SKIP_FORM_TAGS or form in seen or form.startswith("de-") or len(form) > 40:
                    continue
                seen.add(form)
                forms.append((form, eid, " ".join(sorted(tags))))
            if n % 50000 == 0:
                print(f"\r  {n:,} records, {kept:,} entries", end="", flush=True)
    con.executemany("INSERT INTO entries (word,pos,gender,genitive,plural,present3,past,participle,aux,separable,"
                    "comparative,superlative,glosses,topics) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", entries)
    con.executemany("INSERT INTO forms VALUES (?,?,?)", forms)
    con.executemany("INSERT INTO form_of VALUES (?,?,?,?)", links)
    con.executescript("""
        CREATE INDEX entries_word ON entries(word);
        CREATE INDEX entries_word_nocase ON entries(word COLLATE NOCASE);
        CREATE INDEX forms_form ON forms(form COLLATE NOCASE);
        CREATE INDEX form_of_form ON form_of(form COLLATE NOCASE);
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    con.execute("INSERT INTO meta VALUES ('source', ?)", (URL,))
    con.execute("INSERT INTO meta VALUES ('licence', 'CC BY-SA 4.0 (Wiktionary via kaikki.org)')")
    con.execute("INSERT INTO meta VALUES ('built', ?)", (time.strftime("%Y-%m-%d"),))
    con.commit()
    con.execute("VACUUM")
    con.close()
    print(f"\r  {n:,} records → {kept:,} entries, {len(forms):,} inflected forms, {len(links):,} form links "
          f"in {time.time() - t0:.0f} s")
    print(f"  {DB} ({DB.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--redownload", action="store_true", help="download the data again")
    args = ap.parse_args()
    if args.redownload or not RAW.exists():
        download()
    build()
    sys.exit(0)
