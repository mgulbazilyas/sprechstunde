"""Local German dictionary (Wiktionary via kaikki.org), built by scripts/build_dictionary.py.

Used for word lookups in the page, for checking articles / plurals / Perfekt forms in the
tables Lena writes, and for giving the model reliable facts when it explains a sentence.
Everything degrades gracefully if data/dictionary.db has not been built.
"""

import json
import os
import re
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).parent
DB = Path(os.environ.get("DICT_PATH", ROOT / "data" / "dictionary.db"))
ARTICLE = {"m": "der", "f": "die", "n": "das"}
GENDER_OF = {"der": "m", "die": "f", "das": "n"}
POS_NAME = {"noun": "Nomen", "verb": "Verb", "adj": "Adjektiv", "adv": "Adverb", "prep": "Präposition",
            "conj": "Konjunktion", "pron": "Pronomen", "det": "Artikelwort", "article": "Artikel",
            "num": "Zahl", "particle": "Partikel", "intj": "Interjektion", "phrase": "Wendung",
            "prep_phrase": "Wendung", "contraction": "Verschmelzung", "postp": "Postposition"}
WORD = re.compile(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß-]*")

_local = threading.local()


def available() -> bool:
    return DB.exists()


def _con() -> sqlite3.Connection:
    con = getattr(_local, "con", None)
    if con is None:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True, check_same_thread=False)
        con.row_factory = sqlite3.Row
        _local.con = con
    return con


def _entry(row: sqlite3.Row, via: str | None = None) -> dict:
    e = dict(row)
    e["glosses"] = json.loads(e["glosses"] or "[]")
    e["topics"] = json.loads(e["topics"] or "[]")
    e["articles"] = [ARTICLE[g] for g in (e.get("gender") or "") if g in ARTICLE]
    e["pos_de"] = POS_NAME.get(e["pos"], e["pos"])
    if via:
        e["via"] = via
    return e


def lookup(query: str, limit: int = 6) -> list[dict]:
    """Entries for a word: exact, any case, then as an inflected form (ging -> gehen)."""
    if not available():
        return []
    q = query.strip().strip(".,;:!?\"'()[]«»„“")
    if not q:
        return []
    con = _con()
    out: dict[int, dict] = {}

    def add(rows, via=None):
        for r in rows:
            if r["id"] not in out and len(out) < limit:
                out[r["id"]] = _entry(r, via)

    add(con.execute("SELECT * FROM entries WHERE word = ?", (q,)))
    add(con.execute("SELECT * FROM entries WHERE word = ? COLLATE NOCASE", (q,)))
    for link in con.execute("SELECT DISTINCT lemma, pos, description FROM form_of WHERE form = ? COLLATE NOCASE "
                            "LIMIT 6", (q,)):
        add(con.execute("SELECT * FROM entries WHERE word = ? AND pos = ?", (link["lemma"], link["pos"])),
            f"{q}: {link['description']}")
    for f in con.execute("SELECT entry_id, tags FROM forms WHERE form = ? COLLATE NOCASE LIMIT 6", (q,)):
        add(con.execute("SELECT * FROM entries WHERE id = ?", (f["entry_id"],)), f"{q}: {f['tags']} form")
    # a capitalised query is most likely a noun
    entries = list(out.values())
    if q[:1].isupper():
        entries.sort(key=lambda e: e["pos"] != "noun")
    return entries


def _nouns(word: str) -> list[dict]:
    return [_entry(r) for r in _con().execute("SELECT * FROM entries WHERE word = ? AND pos = 'noun'", (word,))]


def _plural_of(word: str) -> list[dict]:
    """'Bohnen' -> the entry 'Bohne' if Wiktionary lists it as a plural form."""
    rows = _con().execute("SELECT DISTINCT lemma FROM form_of WHERE form = ? AND pos = 'noun' "
                          "AND description LIKE '%plural%'", (word,)).fetchall()
    return [e for r in rows for e in _nouns(r["lemma"])]


def _is_word(head: str) -> bool:
    """Is the first part of a compound a real word (Zitronen-, Kühl-, Tomaten-, Hefe-)?"""
    con = _con()
    for h in dict.fromkeys([head, head.rstrip("-"), head[:-1] if head.endswith("s") else head]):
        if len(h) < 3:
            continue
        if con.execute("SELECT 1 FROM entries WHERE word = ? COLLATE NOCASE LIMIT 1", (h,)).fetchone():
            return True
        if con.execute("SELECT 1 FROM form_of WHERE form = ? COLLATE NOCASE LIMIT 1", (h,)).fetchone():
            return True
        if con.execute("SELECT 1 FROM entries WHERE pos = 'verb' AND word IN (?, ?) COLLATE NOCASE LIMIT 1",
                       (h + "en", h + "n")).fetchone():
            return True
    return False


def noun_info(word: str) -> tuple[list[dict], str]:
    """Entries for a noun and how they were found: 'exact', 'plural', 'compound' or ''.
    German compounds take gender and plural from their last part: Kühltheke -> die Theke."""
    entries = _nouns(word)
    if entries:
        return entries, "exact"
    entries = _plural_of(word)
    if entries:
        return entries, "plural"
    if word.endswith("in") and len(word) > 5:  # Kundin, Verkäuferin, Ärztin
        stem = word[:-2]
        base = _nouns(stem) or _nouns(stem + "e") or _nouns(stem.replace("ä", "a").replace("ö", "o").replace("ü", "u"))
        if base:
            return [{**base[0], "word": word, "gender": "f", "plural": word + "nen"}], "compound"
    if "-" in word:  # EC-Karte, Bio-Milch: the part after the last hyphen decides
        head, tail = word.rsplit("-", 1)
        if tail:
            found = _nouns(tail)
            if found:
                return [{**e, "word": word, "plural": ", ".join(f"{head}-{p.strip()}" for p in
                         (e["plural"] or "").split(",") if p.strip()) or None} for e in found], "compound"
            if _plural_of(tail):
                return _plural_of(tail), "plural"
    for k in range(2, len(word) - 2):
        tail = word[k:]
        tail = tail[:1].upper() + tail[1:]
        if len(tail) < 3:
            break
        head = word[:k]
        if not _is_word(head):
            continue
        found = _nouns(tail)
        if found:
            return [{**e, "word": word,
                     "plural": ", ".join(head + p.strip()[:1].lower() + p.strip()[1:]
                                         for p in (e["plural"] or "").split(",") if p.strip()) or None}
                    for e in found], "compound"
        if _plural_of(tail):  # Feuchttücher -> Tücher is a plural
            return _plural_of(tail), "plural"
    return [], ""


def _verbs(word: str) -> list[dict]:
    return [_entry(r) for r in _con().execute("SELECT * FROM entries WHERE word = ? AND pos = 'verb'", (word,))]


def _describe(e: dict) -> str:
    if e["pos"] == "noun":
        return f"{'/'.join(e['articles']) or '?'} {e['word']} (Nomen, pl. {e['plural'] or '–'})"
    if e["pos"] == "verb":
        aux = (e["aux"] or "").split(",")[0].strip()
        perf = f"{'hat' if aux == 'haben' else 'ist'} {e['participle']}" if aux and e["participle"] else "?"
        sep = ", trennbar" if e["separable"] else ""
        return f"{e['word']} (Verb{sep}, Präteritum {e['past'] or '?'}, Perfekt {perf})"
    if e["pos"] == "adj" and e["comparative"]:
        return f"{e['word']} (Adjektiv, {e['comparative']}, {e['superlative']})"
    return f"{e['word']} ({e['pos_de']})"


def facts(text: str, max_words: int = 25) -> str:
    """Dictionary facts for the words of a sentence, for the model's prompt.
    Ambiguous words get up to two readings (e.g. 'meinen': verb meinen / form of mein); the model picks."""
    if not available():
        return ""
    lines, seen = [], set()
    for idx, w in enumerate(WORD.findall(text)):
        if w.lower() in seen or len(lines) >= max_words:
            continue
        seen.add(w.lower())
        found = lookup(w, limit=4)
        if w[:1].isupper() and w.lower() != w:  # sentence start: "Gestern", "Ich"
            found += [e for e in lookup(w.lower(), limit=4) if e["word"][:1].islower()]
        readings, kinds = [], set()
        for e in found:
            key = (e["word"], e["pos"])
            if key in kinds or e["pos"] in ("phrase", "prep_phrase"):
                continue
            # a capitalised noun reading of a function word ("das Ich") only if nothing else exists
            if e["pos"] == "noun" and w[:1].isupper() and idx == 0 and any(x["word"][:1].islower() for x in found):
                continue
            kinds.add(key)
            via = f" [{e['via']}]" if e.get("via") else ""
            readings.append(f"{_describe(e)}{via}: {'; '.join(e['glosses'][:2])[:120]}")
            if len(readings) == 2:
                break
        if readings:
            lines.append(f"- {w} → " + "  OR  ".join(readings))
    return "\n".join(lines)


# ---------------------------------------------------------------- checking tables


def _split(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _plain(cell: str) -> str:
    return re.sub(r"[*_`]", "", cell).strip()


def check_tables(markdown: str) -> tuple[str, dict]:
    """Fix articles, plurals and Perfekt forms in Markdown tables against the dictionary.

    Returns the corrected text and counts: {"fixed": n, "unknown": n, "checked": n}.
    Only rows that clearly are "der/die/das Noun" or "verb | hat/ist participle" are touched.
    """
    stats = {"fixed": 0, "unknown": 0, "checked": 0}
    if not available() or "|" not in markdown:
        return markdown, stats
    lines = markdown.split("\n")
    header: list[str] | None = None
    for i, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            header = None
            continue
        cells = _split(line)
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue  # separator row
        if header is None:
            header = [_plain(c).lower() for c in cells]
            continue
        new = list(cells)
        changed = False

        # nouns: "der Pfirsich" / "**die** Banane" in the first cell
        m = re.match(r"^(\**)(der|die|das)(\**)\s+(\**)([A-ZÄÖÜ][\wäöüß-]*)(\**)(.*)$", cells[0])
        if m:
            art, noun = m.group(2), m.group(5)
            entries, how = noun_info(noun)
            stats["checked"] += 1
            if not entries:
                if "❔" not in cells[0]:
                    new[0] = cells[0] + " ❔"
                    stats["unknown"] += 1
                    changed = True
            else:
                if how == "plural":
                    allowed = {"die"}  # a plural form always takes "die"
                else:
                    allowed = {ARTICLE[g] for e in entries for g in (e["gender"] or "") if g in ARTICLE}
                if allowed and art not in allowed:
                    right = "/".join(sorted(allowed, key=["der", "die", "das"].index))
                    new[0] = cells[0][:m.start(2)] + right + cells[0][m.end(2):] + " ✔︎"
                    stats["fixed"] += 1
                    changed = True
                plurals = [p.strip() for e in entries for p in (e["plural"] or "").split(",") if p.strip()]
                pcol = next((j for j, h in enumerate(header) if "plural" in h), None)
                if plurals and how != "plural" and pcol is not None and pcol < len(cells):
                    raw = _plain(cells[pcol])
                    value = re.sub(r"^die\s+", "", raw).strip()
                    # leave short notation ("-e", "¨-er"), "(e)", "no plural" notes and anything unusual alone
                    plain_word = re.fullmatch(r"[A-ZÄÖÜ][\wäöüß-]+", value or "")
                    if plain_word and value not in plurals and value.lower() not in {p.lower() for p in plurals}:
                        new[pcol] = ("die " if raw.startswith("die ") else "") + plurals[0] + " ✔︎"
                        stats["fixed"] += 1
                        changed = True

        # verbs: infinitive in the first cell and a Perfekt / Partizip column
        vcol = next((j for j, h in enumerate(header) if "perfekt" in h or "partizip" in h), None)
        if not m and vcol is not None and vcol < len(cells):
            inf = re.sub(r"[|·()]", "", _plain(cells[0])).split(" ")[0]
            if re.fullmatch(r"[a-zäöüß]+(en|ern|eln|n)", inf or ""):
                verbs = _verbs(inf)
                stats["checked"] += 1
                if verbs:
                    parts = {p.strip() for v in verbs for p in (v["participle"] or "").split(",") if p.strip()}
                    auxes = {a.strip() for v in verbs for a in (v["aux"] or "").split(",") if a.strip()}
                    cell = _plain(cells[vcol])
                    mm = re.match(r"^(hat|ist|haben|sein)?\s*([\wäöüß-]+)", cell)
                    if mm and parts:
                        aux_word, part = mm.group(1), mm.group(2)
                        aux_ok = not aux_word or not auxes or \
                            ({"hat": "haben", "haben": "haben", "ist": "sein", "sein": "sein"}[aux_word] in auxes)
                        if part not in parts or not aux_ok:
                            first_aux = (verbs[0]["aux"] or "haben").split(",")[0].strip()
                            fixed_aux = ("hat" if first_aux == "haben" else "ist") if aux_word else ""
                            new[vcol] = f"{fixed_aux} {sorted(parts)[0]}".strip() + " ✔︎"
                            stats["fixed"] += 1
                            changed = True
                else:
                    if "❔" not in cells[0]:
                        new[0] = cells[0] + " ❔"
                        stats["unknown"] += 1
                        changed = True
        if changed:
            lines[i] = "| " + " | ".join(new) + " |"
    return "\n".join(lines), stats
