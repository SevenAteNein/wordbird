#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""wordbird: synonyms, antonyms, definitions, rhymes, sentences, translations,
pronunciations and a word finder, from data installed on this machine.

  wordbird [lang] <mode> <word...>
  wordbird [lang] trans <target-lang> <word...>
  wordbird [lang] find <kind> <entry>

See `wordbird help` and pkgs/wordbird/README.md in the NixOS config.
"""

import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
import zlib

MODES = {
    "syn": "syn", "synonym": "syn", "synonyms": "syn",
    "ant": "ant", "antonym": "ant", "antonyms": "ant",
    "def": "def", "definition": "def", "definitions": "def", "meaning": "def",
    "rh": "rh", "rhyme": "rh", "rhymes": "rh",
    "sen": "sen", "sentence": "sen", "sentences": "sen",
    "trans": "trans", "translation": "trans", "translate": "trans",
    "pron": "pron", "pronunciation": "pron", "pronounce": "pron",
    "lemma": "lemma", "forms": "lemma", "inflections": "lemma",
    "binary": "binary", "bin": "binary",
    "morse": "morse",
    "gloss": "gloss", "interlinear": "gloss",
    "ipa": "ipa", "phonetic": "ipa", "transcribe": "ipa",
    "translate-deep": "deep", "deep": "deep", "tdeep": "deep", "translate_deep": "deep",
    "find": "find",
    "help": "help", "-h": "help", "--help": "help",
    "langs": "langs", "languages": "langs",
}

FINDERS = {
    "sw": "sw", "starting-with": "sw",
    "ew": "ew", "ending-with": "ew",
    "cont-exact": "exact", "exact": "exact", "exactly": "exact", "containing-exactly": "exact",
    "cont": "cont", "containing": "cont", "with-letters": "cont", "wletters": "cont",
    "w-letters": "cont", "containing-letters": "cont", "containing-the-letters": "cont",
    "wwf": "wwf", "words-with-friends": "wwf", "with-friends": "wwf",
    "scrab": "scrab", "scrabble": "scrab",
    "cw": "cw", "crossword": "cw", "codeword": "cw",
}

# Letter values. Scrabble's are the published tile values (English and
# German editions); Words With Friends' are its English tile values. Only
# the scores come from the games: the word lists are ENABLE and Wiktionary.
SCRABBLE = {
    "en": dict(zip("abcdefghijklmnopqrstuvwxyz",
                   [1, 3, 3, 2, 1, 4, 2, 4, 1, 8, 5, 1, 3, 1, 1, 3, 10, 1, 1, 1, 1, 4, 4, 8, 4, 10])),
    "de": {**dict(zip("abcdefghijklmnopqrstuvwxyz",
                      [1, 3, 4, 1, 1, 4, 2, 2, 1, 6, 4, 2, 3, 1, 2, 4, 10, 1, 1, 1, 1, 6, 3, 8, 10, 3])),
           "ä": 6, "ö": 8, "ü": 6},
}
WWF = dict(zip("abcdefghijklmnopqrstuvwxyz",
               [1, 4, 4, 2, 1, 4, 3, 3, 1, 10, 5, 2, 4, 2, 1, 4, 10, 1, 1, 1, 2, 5, 4, 8, 3, 10]))

LANG_NAMES = {
    "en": "English", "de": "German", "af": "Afrikaans", "fr": "French", "es": "Spanish",
    "it": "Italian", "nl": "Dutch", "pt": "Portuguese", "ru": "Russian", "pl": "Polish",
    "sv": "Swedish", "da": "Danish", "nb": "Norwegian Bokmål", "fi": "Finnish",
    "el": "Greek", "tr": "Turkish", "ja": "Japanese", "zh": "Chinese", "ko": "Korean",
    "ar": "Arabic", "he": "Hebrew", "la": "Latin", "cs": "Czech", "hu": "Hungarian",
    "uk": "Ukrainian", "ga": "Irish", "cy": "Welsh", "is": "Icelandic", "yi": "Yiddish",
    "eo": "Esperanto", "hi": "Hindi", "fa": "Persian", "id": "Indonesian", "ms": "Malay",
    "bg": "Bulgarian", "bn": "Bengali", "ca": "Catalan", "et": "Estonian", "fil": "Filipino",
    "gu": "Gujarati", "hr": "Croatian", "kn": "Kannada", "lt": "Lithuanian", "lv": "Latvian",
    "ml": "Malayalam", "mr": "Marathi", "pa": "Punjabi", "ro": "Romanian", "sk": "Slovak",
    "sl": "Slovenian", "sr": "Serbian", "sw": "Swahili", "ta": "Tamil", "te": "Telugu", "th": "Thai",
    "ur": "Urdu", "vi": "Vietnamese", "zu": "Zulu", "no": "Norwegian", "nn": "Norwegian Nynorsk",
    "sq": "Albanian", "hy": "Armenian", "az": "Azerbaijani", "eu": "Basque", "be": "Belarusian",
    "bs": "Bosnian", "gl": "Galician", "ka": "Georgian", "kk": "Kazakh", "mk": "Macedonian",
    "mt": "Maltese", "mn": "Mongolian", "ne": "Nepali", "si": "Sinhala", "uz": "Uzbek", "lb": "Luxembourgish",
}

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
TTY = sys.stdout.isatty()


def bold(s):
    return f"\033[1m{s}\033[0m" if TTY else s


def dim(s):
    return f"\033[2m{s}\033[0m" if TTY else s


def die(msg, code=1):
    print(f"wordbird: {msg}", file=sys.stderr)
    sys.exit(code)


def low(w):
    return unicodedata.normalize("NFC", w).lower()


def lname(code):
    return LANG_NAMES.get(code, code)


# --- Data --------------------------------------------------------------------

def data_dirs():
    dirs = []
    if os.environ.get("WORDBIRD_DATA"):
        dirs += os.environ["WORDBIRD_DATA"].split(":")
    dirs.append(os.path.expanduser("~/.local/share/wordbird"))
    return [d for d in dirs if d]


def installed_langs():
    langs = {}
    for d in data_dirs():
        for p in glob.glob(os.path.join(d, "*.sqlite")):
            langs.setdefault(os.path.basename(p)[:-7], p)
    return langs


_dbs = {}


def db(lang, required=True):
    if lang not in _dbs:
        path = installed_langs().get(lang)
        if not path:
            if not required:
                return None
            have = ", ".join(sorted(installed_langs())) or "none"
            die(f"no data for language {lang!r} (installed: {have}). "
                "pkgs/wordbird/README.md says how to add a language.")
        _dbs[lang] = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    return _dbs[lang]


def headword(con, table, lw):
    r = con.execute(f"SELECT word FROM {table} WHERE lw = ? LIMIT 1", (lw,)).fetchone()
    return r[0] if r else None


def lemmas_of(con, word):
    """The lemmas an inflected form belongs to: “mice” → ["mouse"]."""
    try:
        rows = con.execute("SELECT DISTINCT lemma FROM forms WHERE lw = ?", (low(word),)).fetchall()
    except sqlite3.OperationalError:
        return []
    return [r[0] for r in rows]


_followed = set()


def via_lemma(lang, word, has, show):
    """Run show(lemma) for each lemma of word when word itself has nothing.
    Only one step: a lemma's own forms aren't followed further."""
    if has or _followed:
        return None
    con = db(lang, required=False)
    # A word with an entry of its own isn't treated as a form of another
    # (German "käse" is Käse, though it is also a form of the verb käsen).
    if con and con.execute("SELECT 1 FROM defs WHERE lw = ? LIMIT 1", (low(word),)).fetchone():
        return None
    lemmas = [l for l in (lemmas_of(con, word) if con else []) if low(l) != low(word)]
    if not lemmas:
        return None
    _followed.add(word)
    rc = 1
    for lemma in lemmas[:3]:
        print(dim(f"“{word}” is a form of “{lemma}”."))
        rc = min(rc, show(lemma))
        print()
    return rc


POS_NAMES = {
    "noun": "noun", "verb": "verb", "adj": "adjective", "adv": "adverb",
    "pron": "pronoun", "prep": "preposition", "conj": "conjunction",
    "intj": "interjection", "num": "numeral", "det": "determiner",
    "article": "article", "particle": "particle", "name": "proper noun",
    "phrase": "phrase", "prep_phrase": "prepositional phrase",
}


def posname(p):
    return POS_NAMES.get(p, p or "other")


def wrap_list(words, width=None):
    width = width or min(shutil.get_terminal_size((100, 20)).columns, 110)
    line, lines = "  ", []
    for w in words:
        piece = w + ", "
        if len(line) + len(piece) > width and line.strip():
            lines.append(line.rstrip(", "))
            line = "  "
        line += piece
    if line.strip():
        lines.append(line.rstrip(", "))
    return "\n".join(lines)


# --- Modes -------------------------------------------------------------------

def do_rel(lang, word, kind, limit):
    con = db(lang)
    lw = low(word)
    rows = con.execute(
        "SELECT pos, sense, other, src FROM rel WHERE lw = ? AND kind = ? ORDER BY src = 'wordnet', ord",
        (lw, kind)).fetchall()
    rows = [r for r in rows if low(r[2]) != lw]
    label = "Synonyms" if kind == "syn" else "Antonyms"
    rc = via_lemma(lang, word, rows, lambda l: do_rel(lang, l, kind, limit))
    if rc is not None:
        return rc
    if not rows:
        print(f"No {label.lower()} for “{word}” in the {lname(lang)} data.")
        return 1
    print(bold(f"{label} for “{word}” ({lname(lang)})"))
    groups = {}
    for pos, sense, other, src in rows:
        groups.setdefault((pos, sense or ""), []).append(other)
    shown = 0
    for (pos, sense), words in groups.items():
        words = list(dict.fromkeys(words))
        print()
        print(f"{bold(posname(pos))}  {dim(sense) if sense else ''}".rstrip())
        print(wrap_list(words))
        shown += 1
        if limit and shown >= limit:
            rest = len(groups) - shown
            if rest:
                print(dim(f"\n… {rest} more senses (use -a for all)"))
            break
    return 0


def do_def(lang, word, limit, follow=True):
    con = db(lang)
    lw = low(word)
    rows = con.execute("SELECT word, pos, gloss, src FROM defs WHERE lw = ? ORDER BY ord", (lw,)).fetchall()
    lemmas = [l for l in lemmas_of(con, word) if low(l) != lw] if follow else []
    if not rows and not lemmas:
        print(f"No definition for “{word}” in the {lname(lang)} data.")
        return 1
    if rows:
        print(bold(f"Definitions of “{rows[0][0]}” ({lname(lang)})"))
        groups = {}
        for w, pos, gloss, src in rows:
            groups.setdefault((src, pos), [])
            if gloss not in groups[(src, pos)]:
                groups[(src, pos)].append(gloss)
        for (src, pos), glosses in groups.items():
            print()
            print(f"{bold(posname(pos))}  {dim(src)}")
            for i, g in enumerate(glosses[:limit] if limit else glosses, 1):
                print(f"  {i}. {g}")
            if limit and len(glosses) > limit:
                print(dim(f"  … {len(glosses) - limit} more (use -a for all)"))
    # An inflected form ("mice", "Häuser"): its lemma's definitions too.
    for lemma in lemmas[:3]:
        if rows:
            print()
        print(dim(f"“{word}” is {'also ' if rows else ''}a form of “{lemma}”."))
        do_def(lang, lemma, limit, follow=False)
        rows = True
    return 0


def do_sen(lang, word, limit):
    con = db(lang)
    pat = re.compile(r"(?<!\w)(" + re.escape(word) + r")(?!\w)", re.I)
    tokens = re.findall(r"\w+", word)
    rows = []
    if tokens:
        query = " ".join('"' + t + '"' for t in tokens)
        cand = con.execute(
            "SELECT text FROM sent WHERE sent MATCH ? ORDER BY abs(length(text) - 70) LIMIT 5000",
            (query,))
        rows = [t for (t,) in cand if pat.search(t)][:limit or None]
    src = "Tatoeba"
    if not rows:
        rows = [t for (t,) in con.execute("SELECT DISTINCT text FROM examples WHERE lw = ? LIMIT ?",
                                          (low(word), limit or 1000))]
        src = "Wiktionary"
    if not rows:
        print(f"No example sentences with “{word}” in the {lname(lang)} data.")
        return 1
    print(bold(f"Sentences with “{word}” ({lname(lang)})") + "  " + dim(src))
    print()
    for t in rows:
        print("  • " + (pat.sub(lambda m: bold(m.group(1)), t) if TTY else t))
    return 0


def rhyme_keys(con, lang, lw, word):
    rows = con.execute("SELECT rkey, syll FROM rhyme WHERE lw = ?", (lw,)).fetchall()
    if rows:
        return rows
    ipa = espeak_ipa(lang, word)
    if not ipa:
        return []
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from build_data import ipa_rhyme_key  # noqa: E402
    key, syll = ipa_rhyme_key(ipa)
    return [(key, syll)] if key else []


def do_rh(lang, word, limit):
    con = db(lang)
    lw = low(word)
    keys = rhyme_keys(con, lang, lw, word)
    if not keys:
        print(f"No pronunciation for “{word}”, so no rhymes.")
        return 1
    found = {}
    for key, _ in keys:
        for w, syll in con.execute("SELECT word, syll FROM rhyme WHERE rkey = ?", (key,)):
            if low(w) != lw and not low(w).endswith(lw) and not w.isupper():
                found.setdefault(w, syll)
    # Prefer words the finder knows (real words, not names) when there are many.
    if found:
        known = {r[0] for r in con.execute(
            f"SELECT lw FROM finder WHERE lw IN ({','.join('?' * len(found))})",
            [low(w) for w in found])}
        if len(known) >= 5:
            found = {w: s for w, s in found.items() if low(w) in known}
    if not found:
        print(f"No rhymes for “{word}” in the {lname(lang)} data.")
        return 1
    print(bold(f"Words that rhyme with “{word}” ({lname(lang)})"))
    by_syll = {}
    for w, s in sorted(found.items(), key=lambda x: (x[1], low(x[0]))):
        by_syll.setdefault(s, []).append(w)
    for s, words in sorted(by_syll.items()):
        print()
        print(bold(f"{s} syllable{'s' if s != 1 else ''}"))
        print(wrap_list(words[:limit] if limit else words))
        if limit and len(words) > limit:
            print(dim(f"  … {len(words) - limit} more (use -a for all)"))
    return 0


def translations(src, tgt, word):
    """[(source word, sense, target word, roman, via)] from every route the data offers."""
    out = []
    lw = low(word)
    variants = (word, lw, lw[:1].upper() + lw[1:])
    s = db(src, required=False)
    t = db(tgt, required=False)
    if s:
        for w, sense, tw, roman in s.execute(
                "SELECT s.word, s.sense, t.tword, t.roman FROM trans t JOIN tsense s USING (sid) "
                "WHERE t.lw = ? AND t.tlang = ? ORDER BY s.ord, t.rowid", (lw, tgt)):
            out.append((w, sense, tw, roman, ""))
    if t:  # reverse: entries of the target language that translate to the word
        have = {r[2] for r in out}
        for w, sense in t.execute(
                "SELECT DISTINCT s.word, s.sense FROM trans t JOIN tsense s USING (sid) "
                "WHERE t.tlang = ? AND t.tword IN (?, ?, ?)", (src, *variants)):
            if w not in have:
                out.append((word, sense, w, "", ""))
    if not out and src != "en" and tgt != "en" and s:
        # Through English: the word's English translations, then theirs.
        en = list(dict.fromkeys(r[0] for r in s.execute(
            "SELECT t.tword FROM trans t JOIN tsense s USING (sid) "
            "WHERE t.lw = ? AND t.tlang = 'en' ORDER BY s.ord, t.rowid", (lw,))))
        e = db("en", required=False)
        if e:
            if not en:  # or English entries that translate to the word
                en = list(dict.fromkeys(r[0] for r in e.execute(
                    "SELECT s.word FROM trans t JOIN tsense s USING (sid) "
                    "WHERE t.tlang = ? AND t.tword IN (?, ?, ?)", (src, *variants))))
            for ew in en[:6]:
                for sense, tw, roman in e.execute(
                        "SELECT s.sense, t.tword, t.roman FROM trans t JOIN tsense s USING (sid) "
                        "WHERE t.lw = ? AND t.tlang = ? ORDER BY s.ord, t.rowid", (low(ew), tgt)):
                    out.append((word, sense, tw, roman, ew))
    return out


def do_trans(src, tgt, word, limit):
    if src == tgt:
        die("source and target language are the same")
    if not db(src, required=False) and not db(tgt, required=False):
        db(src)  # dies with the "no data" message
    rows = translations(src, tgt, word)
    rc = via_lemma(src, word, rows, lambda l: do_trans(src, tgt, l, limit))
    if rc is not None:
        return rc
    if not rows:
        print(f"No {lname(tgt)} translation for {lname(src)} “{word}” in the installed data.")
        return 1
    print(bold(f"{lname(src)} “{word}” in {lname(tgt)}"))
    groups = {}
    for w, sense, tw, roman, via in rows:
        label = sense or ""
        if via:
            label = f"via English “{via}”" + (f": {sense}" if sense else "")
        groups.setdefault(label, [])
        item = tw + (f" ({roman})" if roman else "")
        if item not in groups[label]:
            groups[label].append(item)
    for i, (label, words) in enumerate(groups.items()):
        if limit and i >= limit:
            print(dim(f"\n… {len(groups) - limit} more senses (use -a for all)"))
            break
        print()
        if label:
            print(dim(label))
        print(wrap_list(words))
    return 0


def paradigms(con, lemma):
    """[(lemma, pos, rows)] stored for a lemma; rows are [form, tags, extra, gloss]."""
    try:
        found = con.execute("SELECT lemma, pos, data FROM paradigm WHERE lw = ? ORDER BY rowid",
                            (low(lemma),)).fetchall()
    except sqlite3.OperationalError:
        die("this data was built before `lemma` existed; rebuild it")
    return [(l, pos, json.loads(zlib.decompress(data))) for l, pos, data in found]


def do_lemma(lang, word, limit):
    con = db(lang)
    lw = low(word)
    tables = paradigms(con, word)
    # "be" means be, not BE, when both exist; any case when only one does.
    exact = [t for t in tables if t[0] == word]
    if exact:
        tables = exact
    elif any(t[0] == lw for t in tables):
        tables = [t for t in tables if t[0] == lw]
    lemmas = [l for l in dict.fromkeys(lemmas_of(con, word)) if low(l) != lw]
    if tables and lemmas:
        # A lemma of its own (German Haus) that is also a form of others
        # (Hau, hausen): name those, don't list them.
        note = dim(f"“{word}” is also a form of " + ", ".join(
            f"“{l}” (wordbird {lang} lemma {l})" for l in lemmas) + ".")
    else:
        note = None
        for lemma in lemmas[:3]:
            more = paradigms(con, lemma)
            more = [t for t in more if t[0] == lemma] or more
            if more:
                print(dim(f"“{word}” is a form of “{lemma}”."))
                tables += more
    if not tables:
        print(f"No forms of “{word}” in the {lname(lang)} data.")
        return 1
    width = shutil.get_terminal_size((110, 20)).columns
    for n, (lemma, pos, rows) in enumerate(tables):
        if n:
            print()
        print(bold(f"Forms of “{lemma}” ({lname(lang)}, {posname(pos)})"))
        glosses = list(dict.fromkeys(g for (g,) in con.execute(
            "SELECT gloss FROM defs WHERE lw = ? AND word = ? AND pos = ? ORDER BY src = 'wordnet', ord",
            (low(lemma), lemma, pos))))
        cap = min(limit, 3) if limit else len(glosses)
        for i, g in enumerate(glosses[:cap], 1):
            print(f"  {i}. {g}")
        if len(glosses) > cap:
            print(dim(f"  … {len(glosses) - cap} more meanings: wordbird {lang} def {lemma}"))
        rows = list(dict.fromkeys(tuple(r) for r in rows))
        if not rows:
            continue
        def own_gloss(form):
            # A form with an entry of its own (German Häuschen): its meaning.
            if form == lemma:
                return ""
            r = con.execute("SELECT gloss FROM defs WHERE lw = ? AND word = ? ORDER BY src = 'wordnet', ord LIMIT 1",
                            (low(form), form)).fetchone()
            return r[0] if r else ""

        cells = [((extra + " " + form).strip(), tags.replace("-", " "), gloss or own_gloss(form))
                 for form, tags, extra, gloss in rows]
        w1 = max(4, min(max(len(c[0]) for c in cells), 32))
        w2 = max(8, min(max(len(c[1]) for c in cells), 44))
        print()
        print(dim(f"  {'form':<{w1}}  {'function':<{w2}}  definition"))
        for form, func, gloss in cells:
            room = max(width - w1 - w2 - 6, 20)
            if TTY and len(gloss) > room:
                gloss = gloss[:room - 1] + "…"
            pad = " " * max(w1 - len(form), 0)
            print(f"  {bold(form)}{pad}  {func:<{w2}}  {gloss}".rstrip())
    if note:
        print()
        print(note)
    return 0


# --- Pronunciation and speech --------------------------------------------------

ESPEAK_VOICES = {"en": "en-us", "de": "de", "af": "af", "fr": "fr-fr", "es": "es", "nl": "nl"}


def espeak_ipa(lang, word):
    exe = shutil.which("espeak-ng")
    if not exe:
        return None
    r = subprocess.run([exe, "-q", "--ipa", "-v", ESPEAK_VOICES.get(lang, lang), word],
                       capture_output=True, text=True)
    return r.stdout.strip() or None


def voice_dirs():
    dirs = []
    if os.environ.get("WORDBIRD_VOICES"):
        dirs += os.environ["WORDBIRD_VOICES"].split(":")
    xdg = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    dirs += [os.path.join(d, "piper-voices") for d in xdg.split(":") if d]
    dirs += ["/run/current-system/sw/share/piper-voices",
             os.path.expanduser("~/.local/share/piper-voices")]
    return list(dict.fromkeys(dirs))


def installed_voices():
    """Piper voices: <dir>/<lang>/<name>/<name>.onnx with <name>.onnx.json beside it."""
    voices = {}
    for d in voice_dirs():
        for model in sorted(glob.glob(os.path.join(d, "**", "*.onnx"), recursive=True)):
            cfg = model + ".json"
            if not os.path.exists(cfg):
                continue
            real = os.path.realpath(model)
            if any(os.path.realpath(v["model"]) == real for v in voices.values()):
                continue
            try:
                with open(cfg) as f:
                    c = json.load(f)
            except (OSError, ValueError):
                c = {}
            code = ((c.get("language") or {}).get("code") or c.get("lang_code") or "").replace("_", "-")
            info = {}
            info_path = os.path.join(os.path.dirname(model), "voice.json")
            if os.path.exists(info_path):
                with open(info_path) as f:
                    info = json.load(f)
            name = info.get("name") or os.path.basename(model)[:-5]
            voices[name] = {"model": model, "lang": code, "default": info.get("default", False),
                            "description": info.get("description", "")}
    return voices


def pick_voice(lang, voices):
    usable = {n: v for n, v in voices.items() if v["lang"].lower().split("-")[0] == lang}
    choices = list(usable.items()) + [("espeak-ng", {"model": None, "lang": lang, "default": False,
                                                     "description": "formant synthesis, every language"})]
    want = os.environ.get("WORDBIRD_VOICE")
    if want:
        for n, v in choices:
            if n == want:
                return n, v
        die(f"WORDBIRD_VOICE={want!r} is not installed for {lname(lang)}")
    default = next((i for i, (n, v) in enumerate(choices) if v.get("default")), 0)
    if not sys.stdin.isatty() or len(choices) == 1:
        return choices[default]
    print()
    print(bold("Speech-synthesis models installed for " + lname(lang) + ":"))
    for i, (n, v) in enumerate(choices, 1):
        mark = "  (default)" if i - 1 == default else ""
        print(f"  {i}. {n}{mark}  {dim(v['description'])}")
    while True:
        try:
            ans = input(f"Pick one [1-{len(choices)}, Enter = {default + 1}]: ").strip()
        except EOFError:
            ans = ""
        if not ans:
            return choices[default]
        if ans.isdigit() and 1 <= int(ans) <= len(choices):
            return choices[int(ans) - 1]
        for n, v in choices:
            if n == ans:
                return n, v


def player():
    for cmd in (["pw-play"], ["paplay"], ["aplay", "-q"], ["afplay"], ["play", "-q"]):
        if shutil.which(cmd[0]):
            return cmd
    return None


def speak(lang, word, name, voice):
    if voice["model"] is None:
        exe = shutil.which("espeak-ng")
        if not exe:
            die("espeak-ng is not installed")
        subprocess.run([exe, "-v", ESPEAK_VOICES.get(lang, lang), word])
        return 0
    piper = shutil.which("piper")
    if not piper:
        die("piper is not installed, so the model cannot speak")
    play = player()
    if not play:
        die("no audio player found (pw-play, paplay, aplay, afplay or play)")
    with tempfile.TemporaryDirectory() as tmp:
        wav = os.path.join(tmp, "word.wav")
        r = subprocess.run([piper, "-m", voice["model"], "-f", wav],
                           input=word + "\n", capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(wav):
            die("piper failed:\n" + (r.stderr or r.stdout).strip())
        if subprocess.run(play + [wav]).returncode != 0:
            die(f"{play[0]} could not play the recording")
    return 0


def do_pron(lang, word, speak_it=True):
    con = db(lang, required=False)
    rows = []
    if con:
        rows = con.execute("SELECT DISTINCT ipa, src FROM pron WHERE lw = ?", (low(word),)).fetchall()
    if not rows:
        ipa = espeak_ipa(lang, word)
        if ipa:
            rows = [("/" + ipa + "/", "espeak-ng")]
    print(bold(f"Pronunciation of “{word}” ({lname(lang)})"))
    if rows:
        for ipa, src in rows:
            print(f"  {ipa}  {dim(src)}")
    else:
        print("  (no IPA in the installed data)")
    if not speak_it:
        return 0
    name, voice = pick_voice(lang, installed_voices())
    print(dim(f"Speaking with {name} …"))
    return speak(lang, word, name, voice)


# --- Word finder ----------------------------------------------------------------

def letters_ok(word, rack):
    """Can the word be made from the rack? '?' or '_' in the rack are blanks."""
    pool = {}
    blanks = 0
    for ch in rack:
        if ch in "?_*.":
            blanks += 1
        else:
            pool[ch] = pool.get(ch, 0) + 1
    used_blank = []
    for ch in word:
        if pool.get(ch):
            pool[ch] -= 1
        elif blanks:
            blanks -= 1
            used_blank.append(ch)
        else:
            return None
    return used_blank


def contains_letters(word, letters):
    pool = {}
    for ch in word:
        pool[ch] = pool.get(ch, 0) + 1
    for ch in letters:
        if not pool.get(ch):
            return False
        pool[ch] -= 1
    return True


def score(word, values, blanks):
    s = sum(values.get(ch, 0) for ch in word)
    return s - sum(values.get(ch, 0) for ch in blanks)


def do_find(lang, kind, entry, limit):
    con = db(lang)
    e = low(entry)
    words = None
    title = ""
    if kind == "sw":
        words = [w for (w,) in con.execute("SELECT word FROM finder WHERE lw >= ? AND lw < ? ORDER BY lw",
                                           (e, e + "\U0010ffff"))]
        title = f"Words starting with “{entry}”"
    elif kind == "ew":
        words = [w for lw, w in con.execute("SELECT lw, word FROM finder") if lw.endswith(e)]
        title = f"Words ending with “{entry}”"
    elif kind == "exact":
        words = [w for lw, w in con.execute("SELECT lw, word FROM finder") if e in lw]
        title = f"Words containing “{entry}”"
    elif kind == "cont":
        letters = [c for c in e if not c.isspace() and c != ","]
        words = [w for lw, w in con.execute("SELECT lw, word FROM finder") if contains_letters(lw, letters)]
        title = f"Words containing the letters {', '.join(letters)}"
    elif kind == "cw":
        pat = "".join("." if c in "?_.*" else re.escape(c) for c in e)
        rx = re.compile(pat + r"\Z")
        words = [w for lw, w in con.execute("SELECT lw, word FROM finder WHERE length(lw) = ?", (len(e),))
                 if rx.match(lw)]
        title = f"Words matching {entry}"
    elif kind in ("scrab", "wwf"):
        values = WWF if kind == "wwf" else SCRABBLE.get(lang, SCRABBLE["en"])
        if kind == "wwf" and lang != "en":
            print(dim("Words With Friends scores are for English tiles."))
        found = []
        for lw, w in con.execute("SELECT lw, word FROM finder WHERE length(lw) <= ?", (len(e),)):
            if len(lw) < 2:
                continue
            blanks = letters_ok(lw, e)
            if blanks is not None:
                found.append((score(lw, values, blanks), w))
        found.sort(key=lambda x: (-x[0], -len(x[1]), x[1]))
        game = "Words With Friends" if kind == "wwf" else "Scrabble"
        print(bold(f"{game} words from the letters “{entry}” ({lname(lang)})"))
        if not found:
            print("  none")
            return 1
        by_len = {}
        for s, w in found:
            by_len.setdefault(len(w), []).append(f"{w} {dim(str(s))}" if TTY else f"{w} ({s})")
        for n in sorted(by_len, reverse=True):
            print()
            print(bold(f"{n} letters"))
            ws = by_len[n]
            print(wrap_list(ws[:limit] if limit else ws))
            if limit and len(ws) > limit:
                print(dim(f"  … {len(ws) - limit} more (use -a for all)"))
        return 0
    words = list(dict.fromkeys(words))
    print(bold(f"{title} ({lname(lang)}): {len(words)}"))
    if not words:
        return 1
    by_len = {}
    for w in words:
        by_len.setdefault(len(w), []).append(w)
    for n in sorted(by_len):
        print()
        print(bold(f"{n} letters"))
        ws = sorted(by_len[n], key=low)
        print(wrap_list(ws[:limit * 5] if limit else ws))
        if limit and len(ws) > limit * 5:
            print(dim(f"  … {len(ws) - limit * 5} more (use -a for all)"))
    return 0


# --- Binary and Morse ---------------------------------------------------------------

def text_arg(rest, mode):
    """The words after the mode, or standard input when there are none."""
    if rest:
        return " ".join(rest)
    if not sys.stdin.isatty():
        return sys.stdin.read().strip()
    die(f"usage: wordbird {mode} <text>   (or pipe text in)")


def do_code(mode, text, opts):
    import codes
    if mode == "binary":
        if opts["decode"] or codes.looks_binary(text):
            try:
                print(codes.from_binary(text))
            except ValueError as e:
                die(str(e))
        else:
            print(codes.to_binary(text))
        return 0
    if opts["decode"] or codes.looks_morse(text):
        print(codes.from_morse(text))
        return 0
    code, skipped = codes.to_morse(text)
    print(code)
    if skipped:
        print(dim("no Morse code for: " + " ".join(skipped)), file=sys.stderr)
    if code and (opts["sound"] or opts["save"]):
        play = player()
        if not play and not opts["save"]:
            die("no audio player found (pw-play, paplay, aplay, afplay or play)")
        try:
            saved = codes.play_morse(code, play, opts["wpm"], opts["save"])
        except RuntimeError as e:
            die(str(e))
        if saved:
            print(dim(f"saved {saved}"), file=sys.stderr)
    return 0


# --- Deep translation (TranslateGemma) ------------------------------------------

def do_deep(src, tgt, rest, opts):
    import deep
    if src == tgt:
        die("source and target language are the same")
    model = opts["model"] or deep.DEFAULT_MODEL
    if len(rest) == 1 and os.path.isfile(os.path.expanduser(rest[0])):
        path, text = os.path.expanduser(rest[0]), None
    else:
        path, text = None, text_arg(rest, "translate-deep <target-lang>")
    try:
        if not deep.ensure_model(model):
            print("Not installed; nothing translated.")
            return 1
        tr = deep.Translator(model, src, tgt, lname)
        if path:
            dest = deep.translate_file(path, tr, tgt, opts["save"])
            if sys.stderr.isatty():
                sys.stderr.write("\n")
            print(f"{lname(src)} → {lname(tgt)}: {dest}")
        else:
            print(tr.text(text))
    except deep.DeepError as e:
        die(str(e))
    return 0


# --- IPA by dialect ------------------------------------------------------------

def pick_dialect(lang, choice):
    import ipa
    dialects = ipa.DIALECTS.get(lang)
    if not dialects:
        return None
    if choice:
        if low(choice) == "all":
            return "all"
        d = ipa.find_dialect(lang, choice)
        if not d:
            die(f"no dialect {choice!r} for {lname(lang)}; one of: " + ", ".join(x[0] for x in dialects))
        return d
    if not sys.stdin.isatty():
        return dialects[0]
    print(bold(f"Which {lname(lang)}?"))
    for i, d in enumerate(dialects, 1):
        print(f"  {i}. {d[1]}" + (dim("  (default)") if i == 1 else ""))
    print(f"  {len(dialects) + 1}. all of them")
    while True:
        try:
            ans = input(f"Pick one [1-{len(dialects) + 1}, Enter = 1]: ").strip()
        except EOFError:
            ans = ""
        if not ans:
            return dialects[0]
        if ans.isdigit() and 1 <= int(ans) <= len(dialects) + 1:
            return dialects[int(ans) - 1] if int(ans) <= len(dialects) else "all"
        d = ipa.find_dialect(lang, ans)
        if d:
            return d


def do_ipa(lang, text, opts):
    import ipa
    if not shutil.which("espeak-ng") and lang not in ("en", "de"):
        die("espeak-ng is not installed")
    dialect = pick_dialect(lang, opts["dialect"])
    con = db(lang, required=False)
    chosen = ipa.DIALECTS[lang] if dialect == "all" else [dialect]
    print(bold(f"IPA ({lname(lang)})") + "  " + dim(text))
    width = max(len(d[1]) for d in chosen if d) if chosen[0] else 0
    for d in chosen:
        out, src = ipa.transcribe(lang, d, text, con)
        if out is None:
            die("espeak-ng is not installed, and the data has no IPA for that")
        label = (d[1].ljust(width) + "  ") if d else ""
        print(f"  {label}/{out}/  {dim(src)}")
    if any(d and (d[3] or (lang, d[0]) in ipa.ORTHO) for d in chosen):
        print(dim("Dialects marked “+ rules” are derived from a base voice by rules for their best-known "
                  "features: an approximation (see README)."))
    return 0


# --- Interlinear gloss -------------------------------------------------------------

LEIPZIG = {
    "1": "first person", "2": "second person", "3": "third person", "ACC": "accusative",
    "CMPR": "comparative", "DAT": "dative", "DEF": "definite", "DIST": "distal", "F": "feminine",
    "FUT": "future", "GEN": "genitive", "HON": "honorific", "IMP": "imperative", "INDF": "indefinite",
    "INF": "infinitive", "M": "masculine", "MIX": "mixed inflection", "N": "neuter", "NEG": "negation",
    "NOM": "nominative", "PASS": "passive", "PL": "plural", "POSS": "possessive", "PRF": "perfect",
    "PROX": "proximal", "PRS": "present", "PST": "past", "PTCP": "participle", "REFL": "reflexive",
    "SBJV": "subjunctive", "SBJV1": "subjunctive I", "SBJV2": "subjunctive II", "SG": "singular",
    "STR": "strong inflection", "SUPL": "superlative", "WK": "weak inflection", "GER": "gerund",
}


def do_gloss(lang, text):
    import gloss
    con = db(lang)
    con_en = db("en", required=False) if lang != "en" else None
    pairs = gloss.gloss_sentence(con, con_en, lang, text)
    width = shutil.get_terminal_size((100, 20)).columns - 2
    print(bold(f"Gloss ({lname(lang)}, Leipzig Glossing Rules)"))
    print()
    for line in gloss.render(pairs, width).split("\n"):
        print("  " + line if line else "")
    used = sorted({t for _, g in pairs for t in re.split(r"[.\-/]", g) if t in LEIPZIG or
                   re.fullmatch(r"[123](SG|PL)", t)})
    legend = []
    for t in used:
        if t in LEIPZIG:
            legend.append(f"{t} {LEIPZIG[t]}")
        else:
            legend.append(f"{t} {LEIPZIG[t[0]]} {LEIPZIG[t[1:]]}")
    if legend:
        print()
        print(dim(wrap_list(legend, width)))
    print(dim("\nFrom dictionary data, not a parser: ambiguities left are shown with /."))
    return 0


# --- Command line ---------------------------------------------------------------

HELP = """\
wordbird: a thesaurus, dictionary, rhyming dictionary, translator and word
finder that works from data installed on this machine.

  wordbird [lang] syn  <word>           synonyms          (also: synonym)
  wordbird [lang] ant  <word>           antonyms          (also: antonym)
  wordbird [lang] def  <word>           definitions       (also: definition)
  wordbird [lang] rh   <word>           rhymes            (also: rhyme)
  wordbird [lang] sen  <word>           example sentences (also: sentence)
  wordbird [lang] pron <word>           IPA, then speaks it (also: pronunciation)
  wordbird [lang] trans <lang> <word>   translation       (also: translation)
  wordbird [lang] lemma <word>          a lemma's forms: what each is, and means
                                        (also: forms, inflections)
  wordbird [lang] find <kind> <entry>   word finder
  wordbird [lang] gloss <sentence>      interlinear morphosyntactic gloss (Leipzig)
  wordbird [lang] ipa <text>            IPA; en, es, fr, de ask which dialect
                                        (--dialect NAME, or all)
  wordbird [lang] translate-deep <lang> <text or file>
                                        machine translation (TranslateGemma via
                                        Ollama); .tex .docx .pdf .txt .md files
                                        come back translated beside the original
  wordbird binary <text>                text as binary (UTF-8 bytes); binary in → text
  wordbird morse <text>                 Morse code; Morse in → text
                                        -s plays it, -o file.wav saves it, --wpm N speed

[lang] is a language code and defaults to en:
  wordbird de def käse          German definitions of Käse
  wordbird de trans af käse     Käse in Afrikaans

find kinds:
  sw  (starting-with)      ew (ending-with)
  exact (cont-exact, exactly, containing-exactly)     letters in that order
  cont (containing, with-letters, wletters, w-letters,
        containing-letters, containing-the-letters)   letters in any order
  scrab (scrabble)  wwf (words-with-friends, with-friends)
                           words from a rack of letters; ? is a blank tile
  cw  (crossword, codeword)  a pattern: c?t or c_t

Options:  -a / --all  show everything, not the first few senses or words
          -n N        show up to N items per group
          -q          (pron) print the IPA only, do not speak

`wordbird langs` lists the installed languages and voices. Pronunciation
asks which installed voice to use; WORDBIRD_VOICE=<name> skips the question.
"""


def main(argv):
    limit = 8
    speak_it = True
    opts = {"decode": False, "sound": False, "wpm": 18, "save": None,
            "dialect": os.environ.get("WORDBIRD_DIALECT"),
            "model": os.environ.get("WORDBIRD_TRANSLATE_MODEL")}
    args = []
    it = iter(argv)
    for a in it:
        if a in ("-a", "--all"):
            limit = 0
        elif a == "-n":
            try:
                limit = int(next(it))
            except (StopIteration, ValueError):
                die("-n needs a number")
        elif a in ("-q", "--quiet", "--no-speak"):
            speak_it = False
        elif a in ("-d", "--decode"):
            opts["decode"] = True
        elif a in ("-s", "--sound", "--audio"):
            opts["sound"] = True
        elif a == "--wpm":
            try:
                opts["wpm"] = max(5, min(60, int(next(it))))
            except (StopIteration, ValueError):
                die("--wpm needs a number (5–60)")
        elif a in ("-o", "--output"):
            try:
                opts["save"] = next(it)
            except StopIteration:
                die("-o needs a file name")
        elif a in ("--dialect", "--variety", "-v"):
            try:
                opts["dialect"] = next(it)
            except StopIteration:
                die("--dialect needs a name (or all)")
        elif a == "--model":
            try:
                opts["model"] = next(it)
            except StopIteration:
                die("--model needs a name, e.g. translategemma:27b")
        elif a.startswith("--dialect="):
            opts["dialect"] = a.split("=", 1)[1]
        elif a == "--":
            args.extend(it)
        else:
            args.append(a)

    if not args:
        print(HELP)
        return 2
    lang = "en"
    if low(args[0]) not in MODES and re.fullmatch(r"[a-z]{2,3}(-[a-z]+)?", low(args[0])) and len(args) > 1:
        lang = low(args.pop(0))
    mode = MODES.get(low(args[0]))
    if not mode:
        die(f"unknown mode {args[0]!r}; try `wordbird help`")
    rest = args[1:]
    if mode == "help":
        print(HELP)
        return 0
    if mode == "langs":
        langs = installed_langs()
        print(bold("Languages") + "  " + (", ".join(f"{c} ({lname(c)})" for c in sorted(langs)) or "none"))
        for c, p in sorted(langs.items()):
            con = db(c)
            meta = dict(con.execute("SELECT key, value FROM meta"))
            print(f"  {c}: {dim(meta.get('sources', p))}")
        voices = installed_voices()
        print(bold("Voices") + "  " + (", ".join(f"{n} ({v['lang']})" for n, v in voices.items()) or "none")
              + ", espeak-ng")
        return 0
    if mode == "trans":
        if len(rest) < 2:
            die("usage: wordbird [lang] trans <target-lang> <word>")
        return do_trans(lang, low(rest[0]), " ".join(rest[1:]), limit)
    if mode == "find":
        if len(rest) < 2:
            die("usage: wordbird [lang] find <kind> <entry>")
        kind = FINDERS.get(low(rest[0]))
        if not kind:
            die(f"unknown finder {rest[0]!r}; kinds: " + ", ".join(sorted(set(FINDERS))))
        return do_find(lang, kind, "".join(rest[1:]), limit)
    if mode == "deep":
        if not rest:
            die("usage: wordbird [lang] translate-deep <target-lang> <text or file>")
        return do_deep(lang, low(rest[0]), rest[1:], opts)
    if mode == "ipa":
        return do_ipa(lang, text_arg(rest, args[0]), opts)
    if mode == "gloss":
        return do_gloss(lang, text_arg(rest, args[0]))
    if mode in ("binary", "morse"):
        return do_code(mode, text_arg(rest, args[0]), opts)
    if not rest:
        die(f"usage: wordbird [lang] {args[0]} <word>")
    word = " ".join(rest)
    if mode in ("syn", "ant"):
        return do_rel(lang, word, mode, limit)
    if mode == "def":
        return do_def(lang, word, limit)
    if mode == "rh":
        return do_rh(lang, word, limit * 5 if limit else 0)
    if mode == "sen":
        return do_sen(lang, word, limit + 2 if limit else 0)
    if mode == "lemma":
        return do_lemma(lang, word, limit)
    if mode == "pron":
        return do_pron(lang, word, speak_it)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except BrokenPipeError:
        sys.exit(0)
