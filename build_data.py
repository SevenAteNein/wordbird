#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build one language's wordbird database (SQLite) from open data.

Run at Nix build time by ./data.nix, never at runtime. Every input is a
local file that Nix fetched with a fixed hash; this script only reads them.

  build_data.py --lang en --out en.sqlite \
      --wiktionary kaikki.org-dictionary-English.jsonl.gz \
      --tatoeba eng_sentences.tsv.bz2 \
      --wordnet <wordnet>/dict --cmudict cmudict.dict --wordlist enable1.txt \
      --espeak-lib <espeak-ng>/lib/libespeak-ng.so --espeak-voice en-us

Inputs other than --lang/--out are optional; whatever is given is used:
  --wiktionary  a wiktextract JSONL(.gz) file: kaikki.org's per-language file
                from the English Wiktionary, or a native extract such as
                de-extract.jsonl.gz from the German one. Only entries whose
                lang_code is --lang are read.
  --tatoeba     Tatoeba's per-language sentence export (id, lang, text).
  --wordnet     WordNet 3.0's dict/ directory (English only).
  --cmudict     CMUdict (English pronunciations; English rhymes).
  --wordlist    one word per line, for the word finder. Without it, the
                finder uses the Wiktionary headwords.
  --espeak-lib  libespeak-ng, to compute IPA and rhymes for words that
                CMUdict does not cover (all words, for languages without it).
"""

import argparse
import bz2
import ctypes
import gzip
import io
import itertools
import json
import os
import re
import sqlite3
import sys
import unicodedata
import zlib

SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE defs(lw TEXT, word TEXT, pos TEXT, gloss TEXT, src TEXT, ord INTEGER);
CREATE TABLE rel(lw TEXT, word TEXT, pos TEXT, kind TEXT, other TEXT, sense TEXT, src TEXT, ord INTEGER);
CREATE TABLE tsense(sid INTEGER PRIMARY KEY, lw TEXT, word TEXT, pos TEXT, sense TEXT, ord INTEGER);
CREATE TABLE trans(sid INTEGER, lw TEXT, tlang TEXT, tword TEXT, roman TEXT);
CREATE TABLE examples(lw TEXT, word TEXT, text TEXT);
CREATE TABLE pron(lw TEXT, word TEXT, ipa TEXT, src TEXT);
CREATE TABLE rhyme(lw TEXT, word TEXT, rkey TEXT, syll INTEGER, src TEXT);
CREATE TABLE finder(lw TEXT, word TEXT);
CREATE TABLE forms(lw TEXT, word TEXT, lemma TEXT);
CREATE TABLE paradigm(lw TEXT, lemma TEXT, pos TEXT, data BLOB);
CREATE TEMP TABLE ptmp(lemma TEXT, pos TEXT, forms TEXT);
CREATE TEMP TABLE ftmp(lemma TEXT, pos TEXT, word TEXT, tags TEXT, gloss TEXT);
CREATE VIRTUAL TABLE sent USING fts5(text, tokenize = 'unicode61 remove_diacritics 0');
"""

INDEXES = """
CREATE INDEX defs_lw ON defs(lw);
CREATE INDEX rel_lw ON rel(lw, kind);
CREATE INDEX trans_lw ON trans(lw, tlang);
CREATE INDEX tsense_lw ON tsense(lw);
CREATE INDEX trans_rev ON trans(tlang, tword);
CREATE INDEX examples_lw ON examples(lw);
CREATE INDEX pron_lw ON pron(lw);
CREATE INDEX rhyme_lw ON rhyme(lw);
CREATE INDEX rhyme_key ON rhyme(rkey);
CREATE INDEX finder_lw ON finder(lw);
CREATE INDEX forms_lw ON forms(lw);
CREATE INDEX paradigm_lw ON paradigm(lw);
"""

# Tags worth showing in front of a gloss, as "(tag)".
SHOWN_TAGS = {
    "transitive", "intransitive", "ambitransitive", "reflexive", "colloquial",
    "informal", "formal", "slang", "vulgar", "derogatory", "offensive",
    "archaic", "obsolete", "dated", "rare", "regional", "dialectal",
    "figuratively", "literally", "humorous", "poetic", "literary",
    "uncountable", "countable", "plural", "British", "US", "Austrian German",
    "Swiss Standard German", "general", "pejorative", "euphemistic",
}

BATCH = 20000


def log(*a):
    print("build_data:", *a, file=sys.stderr, flush=True)


def open_text(path):
    if path.endswith(".gz"):
        return io.TextIOWrapper(gzip.open(path, "rb"), encoding="utf-8")
    if path.endswith(".bz2"):
        return io.TextIOWrapper(bz2.open(path, "rb"), encoding="utf-8")
    return open(path, encoding="utf-8")


def low(w):
    return unicodedata.normalize("NFC", w).lower()


class Writer:
    """Collects rows per table and inserts them in batches."""

    def __init__(self, db):
        self.db = db
        self.rows = {}

    def add(self, table, row):
        rows = self.rows.setdefault(table, [])
        rows.append(row)
        if len(rows) >= BATCH:
            self.flush(table)

    def flush(self, table=None):
        for t in [table] if table else list(self.rows):
            rows = self.rows.get(t)
            if rows:
                marks = ",".join("?" * len(rows[0]))
                self.db.executemany(f"INSERT INTO {t} VALUES ({marks})", rows)
                rows.clear()


# --- Wiktionary (wiktextract JSON) ------------------------------------------

def sense_gloss(sense):
    glosses = sense.get("raw_glosses") or sense.get("glosses") or []
    glosses = [g.strip() for g in glosses if g and g.strip()]
    if not glosses:
        return None
    gloss = " › ".join(dict.fromkeys(glosses))
    tags = [t for t in sense.get("tags", []) if t in SHOWN_TAGS]
    if tags and not gloss.startswith("("):
        gloss = "(" + ", ".join(tags) + ") " + gloss
    return gloss


def rel_items(obj, key):
    for it in obj.get(key) or []:
        w = (it.get("word") or "").strip()
        if w:
            yield it, w


def read_wiktionary(path, lang, out, headwords, related_as_synonyms=False):
    n = 0
    for line in open_text(path):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("lang_code") != lang:
            continue
        word = (e.get("word") or "").strip()
        if not word:
            continue
        n += 1
        lw = low(word)
        pos = e.get("pos") or ""
        senses = e.get("senses") or []
        is_form = all("form-of" in s.get("tags", []) or s.get("form_of") for s in senses) if senses else False
        if is_form:
            # Inflected forms ("plural of …", "Genitiv Singular des …"): which
            # lemma they belong to, their grammatical tags and gloss; the
            # program shows the lemma's entry, and lists them under `lemma`.
            seen, lemmas = set(), set()
            for s in senses:
                tags = " ".join(t for t in s.get("tags", []) if t not in FORM_TAGS_HIDDEN)
                gloss = (s.get("glosses") or [""])[-1].strip()
                for f in s.get("form_of") or s.get("alt_of") or []:
                    lemma = (f.get("word") or "").strip()
                    if lemma and lemma != word and (lemma, tags, gloss) not in seen:
                        seen.add((lemma, tags, gloss))
                        out.add("ftmp", (lemma, pos, word, tags, gloss))
                        if lemma not in lemmas:
                            lemmas.add(lemma)
                            out.add("forms", (lw, word, lemma))
            continue
        table = paradigm(e)
        if table:
            out.add("ptmp", (word, pos, json.dumps(table, ensure_ascii=False, separators=(",", ":"))))
        if pos not in ("name", "character", "symbol", "abbrev", "phrase", "proverb", "affix", "suffix", "prefix", "punct"):
            headwords.add(word)

        sense_by_index = {}
        for i, s in enumerate(senses):
            g = sense_gloss(s)
            if g:
                out.add("defs", (lw, word, pos, g, "wiktionary", i))
            if s.get("sense_index"):
                sense_by_index[s["sense_index"]] = (s.get("glosses") or [""])[-1]
            short = (s.get("glosses") or [""])[-1]
            for kind, key in (("syn", "synonyms"), ("ant", "antonyms")):
                for it, w in rel_items(s, key):
                    out.add("rel", (lw, word, pos, kind, w, short, "wiktionary", i))
            for it in s.get("translations") or []:
                add_trans(out, lw, word, pos, it, short, i)
            shown = 0
            for ex in s.get("examples") or []:
                t = (ex.get("text") or "").strip()
                # Short usage examples only, not dated quotations.
                if not t or ex.get("ref") or ex.get("type") == "quotation" or len(t) > 220:
                    continue
                out.add("examples", (lw, word, t))
                shown += 1
                if shown == 3:
                    break

        def sense_of(it):
            if it.get("sense"):
                return it["sense"]
            si = it.get("sense_index") or ""
            first = si.split(",")[0].strip()
            return sense_by_index.get(si) or sense_by_index.get(first) or ""

        for kind, key in (("syn", "synonyms"), ("ant", "antonyms")):
            for it, w in rel_items(e, key):
                out.add("rel", (lw, word, pos, kind, w, sense_of(it), "wiktionary", 500))
        if related_as_synonyms:
            for it, w in rel_items(e, "coordinate_terms"):
                out.add("rel", (lw, word, pos, "syn", w, sense_of(it), "wiktionary", 600))
        for it in e.get("translations") or []:
            add_trans(out, lw, word, pos, it, sense_of(it), 500)

        _senses.clear()  # sense ids are only reused within one entry
        seen = set()
        for snd in e.get("sounds") or []:
            ipa = (snd.get("ipa") or "").strip()
            if ipa and ipa not in seen and len(seen) < 4:
                seen.add(ipa)
                tags = ", ".join(snd.get("tags") or [])
                out.add("pron", (lw, word, ipa, "wiktionary" + (f" ({tags})" if tags else "")))
    log(f"wiktionary: {n} {lang} entries, {len(headwords)} headwords")


_senses = {}
_next_sid = [0]


# Tags that say how wiktextract read a page, not what a form is.
FORM_TAGS_HIDDEN = {"form-of", "alt-of", "table-tags", "inflection-template", "class",
                    "canonical", "romanization", "error-unknown-tag", "multiword-construction"}


def paradigm(e):
    """A lemma's forms from its entry: [[form, tags, article/pronouns], …]."""
    rows, seen = [], set()
    for f in e.get("forms") or []:
        form = (f.get("form") or "").strip()
        tags = [t for t in f.get("tags") or [] if t not in FORM_TAGS_HIDDEN]
        if not form or form == "-" or not tags or set(f.get("tags") or []) & {"table-tags", "inflection-template", "class", "canonical"}:
            continue
        extra = f.get("article") or "/".join(f.get("pronouns") or [])
        key = (form, " ".join(tags), extra)
        if key not in seen:
            seen.add(key)
            rows.append(list(key))
    return rows


def build_paradigms(db, out):
    """One compressed table per (lemma, part of speech): the forms its own
    entry lists (with article or pronouns), each with the gloss of the
    form's own entry where it has one, then forms only their own entries
    name. Rows: [form, tags, article/pronouns, gloss]."""
    # Both tables sorted by (lemma, pos) and walked side by side.
    ptab = itertools.groupby(db.cursor().execute("SELECT lemma, pos, forms FROM ptmp ORDER BY lemma, pos, rowid"),
                             key=lambda r: (r[0], r[1]))
    ftab = itertools.groupby(db.cursor().execute("SELECT lemma, pos, word, tags, gloss FROM ftmp ORDER BY lemma, pos, rowid"),
                             key=lambda r: (r[0], r[1]))
    p_next = next(ptab, None)
    f_next = next(ftab, None)
    n = 0
    while p_next or f_next:
        key = min(k for k in (p_next and p_next[0], f_next and f_next[0]) if k)
        lemma, pos = key
        rows, fl = [], []
        if p_next and p_next[0] == key:
            for _, _, forms in p_next[1]:
                for form, tags, extra in json.loads(forms):
                    rows.append([form, tags, extra, ""])
            p_next = next(ptab, None)
        if f_next and f_next[0] == key:
            fl = [(w, t, g) for _, _, w, t, g in f_next[1]]
            f_next = next(ftab, None)
        index = {}
        for i, r in enumerate(rows):
            index.setdefault(r[0], []).append(i)
        for word, tags, gloss in fl:
            # The gloss goes to the table rows of that form whose tags include
            # all of the form entry's tags (German "schönes" + nominative
            # singular neuter strong → that row, not the accusative one);
            # a form the table lacks gets a row of its own.
            want = set(tags.split())
            hits = [i for i in index.get(word, []) if want and want <= set(rows[i][1].split())]
            if not want and len(index.get(word, [])) == 1:
                hits = index[word]
            for i in hits:
                if not rows[i][3]:
                    rows[i][3] = gloss
            if not hits:
                index.setdefault(word, []).append(len(rows))
                rows.append([word, tags, "", gloss])
        if rows:
            data = zlib.compress(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode(), 9)
            out.add("paradigm", (low(lemma), lemma, pos, data))
            n += 1
    out.flush()
    db.execute("DROP TABLE ptmp")
    db.execute("DROP TABLE ftmp")
    log(f"paradigms: {n}")


def add_trans(out, lw, word, pos, it, sense, order):
    code = it.get("lang_code") or it.get("code")
    tw = (it.get("word") or "").strip()
    if not code or not tw or tw == "-":
        return
    key = (lw, word, pos, it.get("sense") or sense or "", order)
    sid = _senses.get(key)
    if sid is None:
        _next_sid[0] += 1
        sid = _senses[key] = _next_sid[0]
        out.add("tsense", (sid,) + key)
    out.add("trans", (sid, lw, code, tw, it.get("roman") or ""))


# --- WordNet 3.0 ---------------------------------------------------------------

WN_POS = {"n": "noun", "v": "verb", "a": "adj", "s": "adj", "r": "adv"}


def read_wordnet(dictdir, out):
    synsets = {}
    for fname in ("data.noun", "data.verb", "data.adj", "data.adv"):
        with open(os.path.join(dictdir, fname), encoding="latin-1") as f:
            for line in f:
                if line.startswith("  "):
                    continue
                head, _, gloss = line.partition(" | ")
                p = head.split()
                offset, ss_type = p[0], p[2]
                wcnt = int(p[3], 16)
                words = [p[4 + 2 * i] for i in range(wcnt)]
                words = [re.sub(r"\(.*\)$", "", w).replace("_", " ") for w in words]
                k = 4 + 2 * wcnt
                pcnt = int(p[k])
                ptrs = []
                for j in range(pcnt):
                    sym, off, ptype, st = p[k + 1 + 4 * j: k + 5 + 4 * j]
                    ptrs.append((sym, off + ptype.replace("s", "a"), int(st[:2], 16), int(st[2:], 16)))
                definition = gloss.split('; "')[0].strip().rstrip(";")
                synsets[offset + ss_type.replace("s", "a")] = (WN_POS[ss_type], words, ptrs, definition)
    n = 0
    for key, (pos, words, ptrs, definition) in synsets.items():
        for wi, w in enumerate(words):
            lw = low(w)
            out.add("defs", (lw, w, pos, definition, "wordnet", 1000 + n % 1000))
            for other in words:
                if other != w:
                    out.add("rel", (lw, w, pos, "syn", other, definition, "wordnet", 100))
            for sym, target, src_n, dst_n in ptrs:
                if target not in synsets:
                    continue
                tpos, twords, _, tdef = synsets[target]
                if sym == "&":  # similar to (adjective clusters)
                    for other in twords:
                        out.add("rel", (lw, w, pos, "syn", other, definition, "wordnet", 150))
                elif sym == "!" and src_n in (0, wi + 1):
                    for ti, other in enumerate(twords):
                        if dst_n in (0, ti + 1):
                            out.add("rel", (lw, w, pos, "ant", other, definition, "wordnet", 100))
        n += 1
    log(f"wordnet: {n} synsets")


# --- Pronunciation and rhymes --------------------------------------------------

ARPA_IPA = {
    "AA": "ɑ", "AE": "æ", "AH": "ʌ", "AO": "ɔ", "AW": "aʊ", "AY": "aɪ",
    "EH": "ɛ", "ER": "ɝ", "EY": "eɪ", "IH": "ɪ", "IY": "i", "OW": "oʊ",
    "OY": "ɔɪ", "UH": "ʊ", "UW": "u", "B": "b", "CH": "tʃ", "D": "d",
    "DH": "ð", "F": "f", "G": "ɡ", "HH": "h", "JH": "dʒ", "K": "k", "L": "l",
    "M": "m", "N": "n", "NG": "ŋ", "P": "p", "R": "ɹ", "S": "s", "SH": "ʃ",
    "T": "t", "TH": "θ", "V": "v", "W": "w", "Y": "j", "Z": "z", "ZH": "ʒ",
}


def arpa_to_ipa(phones):
    out = []  # (symbol, is_vowel)
    for ph in phones:
        base, stress = ph.rstrip("012"), ph[len(ph.rstrip("012")):]
        sym = ARPA_IPA.get(base, base.lower())
        if base == "AH" and stress == "0":
            sym = "ə"
        if base == "ER" and stress == "0":
            sym = "ɚ"
        mark = "ˈ" if stress == "1" else "ˌ" if stress == "2" else ""
        if mark:
            # The stress mark goes before the syllable: before the consonant
            # in front of the vowel, if there is one.
            if all(not v for _, v in out):
                at = 0  # word-initial consonants all belong to this syllable
            elif out and not out[-1][1]:
                at = len(out) - 1
            else:
                at = len(out)
            out.insert(at, (mark, True))
        out.append((sym, bool(stress)))
    return "/" + "".join(sym for sym, _ in out) + "/"


def cmu_rhyme_key(phones):
    vowels = [i for i, ph in enumerate(phones) if ph[-1].isdigit()]
    if not vowels:
        return None, 0
    stressed = [i for i in vowels if phones[i].endswith("1")] or [i for i in vowels if phones[i].endswith("2")] or vowels
    start = stressed[-1]
    key = " ".join(ph.rstrip("012") for ph in phones[start:])
    return key, len(vowels)


def read_cmudict(path, out, have_pron):
    n = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#")[0].strip()
            if not line or line.startswith(";;;"):
                continue
            word, *phones = line.split()
            word = re.sub(r"\(\d+\)$", "", word)
            lw = low(word)
            key, syll = cmu_rhyme_key(phones)
            if key:
                out.add("rhyme", (lw, word, key, syll, "cmudict"))
            out.add("pron", (lw, word, arpa_to_ipa(phones), "CMUdict (US)"))
            have_pron.add(lw)
            n += 1
    log(f"cmudict: {n} pronunciations")


IPA_VOWELS = set("aeiouyæøœɑɒɐɔəɘɛɜɞɤɨɪʉʊʌʏɯɵɶɚɝɪ̈ʊ̈ãẽĩõũɛ̃ɔ̃œ̃ɑ̃")
STRIP_MARKS = "ˈˌ.‿͡"


def ipa_rhyme_key(ipa):
    """From the vowel of the last stressed syllable to the end."""
    s = ipa.strip("/[] ")
    if not s:
        return None, 0
    syll = sum(1 for i, ch in enumerate(s) if ch in IPA_VOWELS and (i == 0 or s[i - 1] not in IPA_VOWELS))
    start = s.rfind("ˈ")
    start = 0 if start < 0 else start + 1
    i = start
    while i < len(s) and s[i] not in IPA_VOWELS:
        i += 1
    if i == len(s):  # no vowel after the stress mark: take the last vowel group
        j = len(s) - 1
        while j >= 0 and s[j] not in IPA_VOWELS:
            j -= 1
        while j > 0 and s[j - 1] in IPA_VOWELS:
            j -= 1
        if j < 0:
            return None, syll
        i = j
    key = "".join(ch for ch in s[i:] if ch not in STRIP_MARKS)
    return key or None, syll


class Espeak:
    """espeak-ng through its C library: one word in, IPA out."""

    def __init__(self, lib, voice):
        self.lib = ctypes.CDLL(lib)
        self.lib.espeak_Initialize.restype = ctypes.c_int
        data = os.environ.get("ESPEAK_DATA_PATH")
        rate = self.lib.espeak_Initialize(1, 0, data.encode() if data else None, 0)
        if rate <= 0:
            raise RuntimeError("espeak_Initialize failed")
        if self.lib.espeak_SetVoiceByName(voice.encode()) != 0:
            raise RuntimeError(f"espeak-ng has no voice {voice!r}")
        self.lib.espeak_TextToPhonemes.restype = ctypes.c_char_p
        self.lib.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]

    def ipa(self, text):
        buf = ctypes.c_char_p(text.encode("utf-8"))
        parts = []
        while buf.value:
            r = self.lib.espeak_TextToPhonemes(ctypes.byref(buf), 1, 0x02)
            if r:
                parts.append(r.decode("utf-8", "replace").strip())
        return " ".join(p for p in parts if p)


# --- Sentences ---------------------------------------------------------------

def read_tatoeba(path, db):
    n = 0
    rows = []
    for line in open_text(path):
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 3:
            continue
        text = parts[2].strip()
        if 8 <= len(text) <= 200:
            rows.append((text,))
            n += 1
        if len(rows) >= BATCH:
            db.executemany("INSERT INTO sent(text) VALUES (?)", rows)
            rows.clear()
    db.executemany("INSERT INTO sent(text) VALUES (?)", rows)
    log(f"tatoeba: {n} sentences")


# --- Main ---------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--wiktionary")
    ap.add_argument("--related-as-synonyms", action="store_true",
                    help="count coordinate_terms as synonyms: right for the German Wiktionary "
                         "(its 'Sinnverwandte Wörter'), wrong for the English one (sibling terms)")
    ap.add_argument("--tatoeba")
    ap.add_argument("--wordnet")
    ap.add_argument("--cmudict")
    ap.add_argument("--wordlist")
    ap.add_argument("--espeak-lib")
    ap.add_argument("--espeak-voice")
    ap.add_argument("--meta", action="append", default=[], help="key=value, stored in the meta table")
    a = ap.parse_args()

    if os.path.exists(a.out):
        os.remove(a.out)
    db = sqlite3.connect(a.out)
    db.execute("PRAGMA journal_mode = OFF")
    db.execute("PRAGMA synchronous = OFF")
    db.executescript(SCHEMA)
    out = Writer(db)

    meta = {"lang": a.lang}
    for kv in a.meta:
        k, _, v = kv.partition("=")
        meta[k] = v
    out.rows["meta"] = list(meta.items())

    headwords = set()
    if a.wiktionary:
        read_wiktionary(a.wiktionary, a.lang, out, headwords, a.related_as_synonyms)
    if a.wordnet:
        read_wordnet(a.wordnet, out)

    have_pron = set()
    if a.cmudict:
        read_cmudict(a.cmudict, out, have_pron)

    if a.wordlist:
        with open(a.wordlist, encoding="utf-8") as f:
            finder = {w.strip() for w in f if w.strip()}
    else:
        finder = {w for w in headwords if re.fullmatch(r"[^\W\d_]+", w)}
    for w in sorted(finder):
        out.add("finder", (low(w), w))
    log(f"finder: {len(finder)} words")

    es = None
    if a.espeak_lib and a.espeak_voice:
        try:
            es = Espeak(a.espeak_lib, a.espeak_voice)
        except (OSError, RuntimeError) as e:
            log(f"espeak-ng unusable ({e}); rhymes from Wiktionary's IPA instead")
    if es:
        n = 0
        for w in sorted(finder | {w for w in headwords if re.fullmatch(r"[^\W\d_]+", w)}):
            lw = low(w)
            if lw in have_pron:
                continue
            have_pron.add(lw)
            ipa = es.ipa(w)
            if not ipa:
                continue
            out.add("pron", (lw, w, "/" + ipa + "/", "espeak-ng"))
            key, syll = ipa_rhyme_key(ipa)
            if key:
                out.add("rhyme", (lw, w, key, syll, "espeak-ng"))
            n += 1
        log(f"espeak-ng: {n} pronunciations")

    out.flush()
    build_paradigms(db, out)
    if not es and not a.cmudict:
        # No espeak-ng: rhymes from the IPA Wiktionary gives for lemmas.
        n = 0
        seen = set()
        for lw, w, ipa in db.execute("SELECT lw, word, ipa FROM pron WHERE src LIKE 'wiktionary%' ORDER BY rowid").fetchall():
            if lw in seen:
                continue
            seen.add(lw)
            key, syll = ipa_rhyme_key(ipa)
            if key:
                out.add("rhyme", (lw, w, key, syll, "wiktionary"))
                n += 1
        out.flush()
        log(f"rhymes from Wiktionary IPA: {n}")
    if a.tatoeba:
        read_tatoeba(a.tatoeba, db)

    log("indexing")
    db.executescript(INDEXES)
    db.execute("INSERT INTO sent(sent) VALUES ('optimize')")
    db.commit()
    db.execute("VACUUM")
    db.close()
    log("done:", a.out)


if __name__ == "__main__":
    main()
