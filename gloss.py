# SPDX-License-Identifier: GPL-3.0-or-later
"""wordbird gloss: an interlinear morphosyntactic gloss of a sentence, with
Leipzig Glossing Rules abbreviations, from the forms tables in the data.

  Die      Kind-er   spiel-en        im                  Garten
  the.PL   child-PL  play-PRS.3PL    in.the.DAT.SG.M/N   garden.M?

How it works: each word is looked up as an inflected form (which lemma, which
tags), as a lemma, or in a small table of closed-class words (articles,
pronouns, contractions) whose Leipzig glosses are fixed. The lexical part of
the gloss is the lemma's English meaning (for English: the lemma itself),
taken from the translation tables. Where the data allows several analyses,
determiners and adjectives are matched with the following noun, a noun phrase
before the first verb is taken as the subject (nominative), and the finite verb
is matched with it in person and number; what stays ambiguous is shown with
"/" (NOM/ACC). This is a dictionary-based gloss, not a parser: check it.
"""

import json
import re
import sqlite3
import unicodedata
import zlib

# Wiktionary's (wiktextract's) tags → Leipzig abbreviations, by category.
CATEGORIES = [
    ("definiteness", {"definite": "DEF", "indefinite": "INDF"}),
    ("gender", {"masculine": "M", "feminine": "F", "neuter": "N"}),
    ("case", {"nominative": "NOM", "genitive": "GEN", "dative": "DAT", "accusative": "ACC",
              "vocative": "VOC", "ablative": "ABL", "locative": "LOC", "instrumental": "INS"}),
    ("tense", {"present": "PRS", "past": "PST", "preterite": "PST", "future": "FUT",
               "perfect": "PRF", "pluperfect": "PLUPRF", "imperfect": "IPFV"}),
    ("mood", {"subjunctive": "SBJV", "subjunctive-i": "SBJV1", "subjunctive-ii": "SBJV2",
              "imperative": "IMP", "conditional": "COND", "indicative": ""}),
    ("person", {"first-person": "1", "second-person": "2", "third-person": "3"}),
    ("number", {"singular": "SG", "plural": "PL", "dual": "DU"}),
    ("voice", {"passive": "PASS", "active": ""}),
    ("nonfinite", {"infinitive": "INF", "participle": "PTCP", "participle-1": "PTCP.PRS",
                   "participle-2": "PTCP.PST", "gerund": "GER", "supine": "SUP"}),
    ("degree", {"comparative": "CMPR", "superlative": "SUPL", "positive": ""}),
    ("inflection", {"strong": "STR", "weak": "WK", "mixed": "MIX"}),
]
TAG_CAT = {tag: (cat, abbr) for cat, table in CATEGORIES for tag, abbr in table.items()}
ORDER = [c for c, _ in CATEGORIES]

PRONOUN_PERSON = {
    "ich": ("1", "SG"), "du": ("2", "SG"), "er": ("3", "SG"), "es": ("3", "SG"),
    "sie": ("3", "PL"),  # paradigms write the 3SG row er/sie/es, the 3PL row sie
    "er/sie/es": ("3", "SG"), "wir": ("1", "PL"), "ihr": ("2", "PL"),
    "I": ("1", "SG"), "you": ("2", "SG"), "he": ("3", "SG"), "she": ("3", "SG"), "it": ("3", "SG"),
    "he/she/it": ("3", "SG"), "we": ("1", "PL"), "they": ("3", "PL"),
}

# Closed-class words: fixed Leipzig glosses, several where the form is
# ambiguous. Each analysis: (gloss, {category: value}).
def _a(gloss, **feats):
    return (gloss, feats)


CLOSED = {
    "en": {
        "the": [_a("DEF")], "a": [_a("INDF")], "an": [_a("INDF")],
        "i": [_a("1SG.NOM", person="1", number="SG", case="NOM")],
        "me": [_a("1SG.ACC", person="1", number="SG", case="ACC")],
        "my": [_a("1SG.POSS")], "you": [_a("2"), ], "your": [_a("2.POSS")],
        "he": [_a("3SG.M.NOM", person="3", number="SG", case="NOM")],
        "him": [_a("3SG.M.ACC", person="3", number="SG", case="ACC")], "his": [_a("3SG.M.POSS")],
        "she": [_a("3SG.F.NOM", person="3", number="SG", case="NOM")],
        "her": [_a("3SG.F.ACC/POSS")], "it": [_a("3SG.N", person="3", number="SG")], "its": [_a("3SG.N.POSS")],
        "we": [_a("1PL.NOM", person="1", number="PL", case="NOM")],
        "us": [_a("1PL.ACC", person="1", number="PL", case="ACC")], "our": [_a("1PL.POSS")],
        "they": [_a("3PL.NOM", person="3", number="PL", case="NOM")],
        "them": [_a("3PL.ACC", person="3", number="PL", case="ACC")], "their": [_a("3PL.POSS")],
        "this": [_a("PROX.SG")], "these": [_a("PROX.PL")], "that": [_a("DIST.SG")], "those": [_a("DIST.PL")],
        "not": [_a("NEG")], "n't": [_a("NEG")], "to": [_a("to")], "'s": [_a("POSS")],
    },
    "de": {
        "der": [_a("the.M.NOM.SG", gender="M", case="NOM", number="SG"),
                _a("the.F.GEN.SG", gender="F", case="GEN", number="SG"),
                _a("the.F.DAT.SG", gender="F", case="DAT", number="SG"),
                _a("the.GEN.PL", case="GEN", number="PL")],
        "die": [_a("the.F.NOM.SG", gender="F", case="NOM", number="SG"),
                _a("the.F.ACC.SG", gender="F", case="ACC", number="SG"),
                _a("the.NOM.PL", case="NOM", number="PL"), _a("the.ACC.PL", case="ACC", number="PL")],
        "das": [_a("the.N.NOM.SG", gender="N", case="NOM", number="SG"),
                _a("the.N.ACC.SG", gender="N", case="ACC", number="SG")],
        "des": [_a("the.M.GEN.SG", gender="M", case="GEN", number="SG"),
                _a("the.N.GEN.SG", gender="N", case="GEN", number="SG")],
        "dem": [_a("the.M.DAT.SG", gender="M", case="DAT", number="SG"),
                _a("the.N.DAT.SG", gender="N", case="DAT", number="SG")],
        "den": [_a("the.M.ACC.SG", gender="M", case="ACC", number="SG"),
                _a("the.DAT.PL", case="DAT", number="PL")],
        "ein": [_a("a.M.NOM.SG", gender="M", case="NOM", number="SG"),
                _a("a.N.NOM.SG", gender="N", case="NOM", number="SG"),
                _a("a.N.ACC.SG", gender="N", case="ACC", number="SG")],
        "eine": [_a("a.F.NOM.SG", gender="F", case="NOM", number="SG"),
                 _a("a.F.ACC.SG", gender="F", case="ACC", number="SG")],
        "einen": [_a("a.M.ACC.SG", gender="M", case="ACC", number="SG")],
        "einem": [_a("a.M.DAT.SG", gender="M", case="DAT", number="SG"),
                  _a("a.N.DAT.SG", gender="N", case="DAT", number="SG")],
        "einer": [_a("a.F.GEN.SG", gender="F", case="GEN", number="SG"),
                  _a("a.F.DAT.SG", gender="F", case="DAT", number="SG")],
        "eines": [_a("a.M.GEN.SG", gender="M", case="GEN", number="SG"),
                  _a("a.N.GEN.SG", gender="N", case="GEN", number="SG")],
        "ich": [_a("1SG.NOM", person="1", number="SG", case="NOM")],
        "mich": [_a("1SG.ACC", person="1", number="SG", case="ACC")],
        "mir": [_a("1SG.DAT", person="1", number="SG", case="DAT")],
        "du": [_a("2SG.NOM", person="2", number="SG", case="NOM")],
        "dich": [_a("2SG.ACC", person="2", number="SG", case="ACC")],
        "dir": [_a("2SG.DAT", person="2", number="SG", case="DAT")],
        "er": [_a("3SG.M.NOM", person="3", number="SG", case="NOM")],
        "ihn": [_a("3SG.M.ACC", person="3", number="SG", case="ACC")],
        "ihm": [_a("3SG.M/N.DAT", person="3", number="SG", case="DAT")],
        "es": [_a("3SG.N.NOM/ACC", person="3", number="SG", case="NOM")],
        "sie": [_a("3SG.F.NOM", person="3", number="SG", case="NOM"),
                _a("3PL.NOM", person="3", number="PL", case="NOM"),
                _a("3SG.F/3PL.ACC", case="ACC")],
        "Sie": [_a("2.HON.NOM", person="3", number="PL", case="NOM")],
        "ihr": [_a("2PL.NOM", person="2", number="PL", case="NOM"), _a("3SG.F.DAT", case="DAT")],
        "wir": [_a("1PL.NOM", person="1", number="PL", case="NOM")],
        "uns": [_a("1PL.ACC/DAT", person="1", number="PL")],
        "euch": [_a("2PL.ACC/DAT", person="2", number="PL")],
        "ihnen": [_a("3PL.DAT", person="3", number="PL", case="DAT")],
        "sich": [_a("REFL")], "nicht": [_a("NEG")], "zu": [_a("to")],
        "im": [_a("in.the.M/N.DAT.SG", case="DAT", number="SG")],
        "am": [_a("at.the.M/N.DAT.SG", case="DAT", number="SG")],
        "zum": [_a("to.the.M/N.DAT.SG", case="DAT", number="SG")],
        "zur": [_a("to.the.F.DAT.SG", gender="F", case="DAT", number="SG")],
        "vom": [_a("from.the.M/N.DAT.SG", case="DAT", number="SG")],
        "beim": [_a("at.the.M/N.DAT.SG", case="DAT", number="SG")],
        "ins": [_a("into.the.N.ACC.SG", gender="N", case="ACC", number="SG")],
        "ans": [_a("onto.the.N.ACC.SG", gender="N", case="ACC", number="SG")],
    },
}

def closed_pos(g):
    """Pronoun, particle or determiner, from a closed-class gloss."""
    if re.match(r"[123]|REFL|2\.HON", g):
        return "pron"
    if g in ("NEG", "to", "POSS"):
        return "particle"
    return "det"


# Articles that a noun's paradigm row names, as features to agree with.
ARTICLE_FEATS = {"de": {k: v for k, v in CLOSED["de"].items()
                        if k in ("der", "die", "das", "des", "dem", "den")}}

# "first-person singular simple past indicative of be",
# "1. Person Singular Indikativ Präteritum Aktiv des Verbs sein"
FORM_GLOSS = re.compile(r"^(?:\(.*?\) )?(.*?)(?: of| des (?:Verbs|Substantivs|Adjektivs|Pronomens|Artikels|Numerales)) "
                        r"([\w'’-]+)[.:]?(?: \(.*\))?$")
GLOSS_TAGS = {
    "past": "past", "present": "present", "future": "future", "plural": "plural", "singular": "singular",
    "first-person": "first-person", "second-person": "second-person", "third-person": "third-person",
    "participle": "participle", "subjunctive": "subjunctive", "imperative": "imperative",
    "comparative": "comparative", "superlative": "superlative", "gerund": "gerund",
    "präsens": "present", "präteritum": "past", "futur": "future", "nominativ": "nominative",
    "genitiv": "genitive", "dativ": "dative", "akkusativ": "accusative", "imperativ": "imperative",
    "konjunktiv": "subjunctive", "partizip": "participle", "maskulinum": "masculine",
    "femininum": "feminine", "neutrum": "neuter", "komparativ": "comparative",
    "superlativ": "superlative", "passiv": "passive",
}

GLOSS_PERSON = re.compile(r"\b([123])\. Person\b|\b(first|second|third)-person\b", re.I)
ORDINAL = {"first": "1", "second": "2", "third": "3"}
PERSON_WORDS = re.compile(r"\b(Singular|Plural|singular|plural)\b")


def low(w):
    return unicodedata.normalize("NFC", w).lower()


def tokenize(text):
    """Words (with internal apostrophes/hyphens) and punctuation marks."""
    return re.findall(r"\w+(?:[’'\-]\w+)*|[^\w\s]", text)


class Analysis:
    def __init__(self, lemma, pos, feats, meaning=None, fixed=None, src="own"):
        self.src = src            # form (a form's entry), gloss ("… of X"), own (the word's entry)
        self.lemma = lemma
        self.pos = pos
        self.feats = feats        # {category: value}
        self.meaning = meaning    # lexical gloss
        self.fixed = fixed        # a complete gloss (closed-class words)

    def key(self):
        return (self.lemma, self.pos, tuple(sorted(self.feats.items())), self.fixed)


def feats_from(tags, extra="", gloss=""):
    feats = {}
    for t in tags.split():
        if t in TAG_CAT:
            cat, abbr = TAG_CAT[t]
            if abbr:
                feats[cat] = abbr
    if "person" not in feats:
        if extra in PRONOUN_PERSON:
            feats["person"], n = PRONOUN_PERSON[extra]
            feats.setdefault("number", n)
        else:
            m = GLOSS_PERSON.search(gloss or "")
            if m:
                feats["person"] = m.group(1) or ORDINAL[m.group(2).lower()]
    if "number" not in feats and gloss:
        m = PERSON_WORDS.search(gloss)
        if m and "person" in feats:
            feats["number"] = "SG" if m.group(1).lower() == "singular" else "PL"
    if extra and extra in ARTICLE_FEATS.get("de", {}):
        feats["_article"] = extra
    return feats


def paradigm_rows(con, lemma):
    out = []
    for l, pos, data in con.execute("SELECT lemma, pos, data FROM paradigm WHERE lw = ?", (low(lemma),)):
        if l == lemma or l == low(lemma) or low(l) == low(lemma):
            out.append((l, pos, json.loads(zlib.decompress(data))))
    return out


def analyses(con, lang, word, first):
    """Every reading of one word the data offers."""
    found = []
    closed = CLOSED.get(lang, {})
    for key in ((word, low(word)) if not first else (low(word), word)):
        if key in closed:
            return [Analysis(key, closed_pos(g), dict(f), fixed=g) for g, f in closed[key]]
    lw = low(word)
    lemmas = [r[0] for r in con.execute("SELECT DISTINCT lemma FROM forms WHERE lw = ?", (lw,))]
    for lemma in lemmas:
        for l, pos, rows in paradigm_rows(con, lemma):
            for form, tags, extra, gloss in rows:
                if "auxiliary" in tags.split():
                    continue  # "sein: auxiliary perfect" names the auxiliary, isn't a form
                if form == word or (first and low(form) == lw):
                    found.append(Analysis(l, pos, feats_from(tags, extra, gloss), src="form"))
    # The word as a lemma of its own (or its own row in its paradigm).
    for l, pos, rows in paradigm_rows(con, word):
        if l != word and not first and l[:1].isupper() != word[:1].isupper():
            continue
        own = [r for r in rows if r[0] == l and "auxiliary" not in r[1].split()]
        if own:
            for form, tags, extra, gloss in own:
                found.append(Analysis(l, pos, feats_from(tags, extra, gloss)))
        else:
            found.append(Analysis(l, pos, {}))
    # Forms whose entry has other senses too keep their "… of <lemma>"
    # glosses among the definitions: English "was", German "war".
    for w, pos, g in con.execute("SELECT word, pos, gloss FROM defs WHERE lw = ? AND src = 'wiktionary'", (lw,)):
        if w != word and not first:
            continue
        m = FORM_GLOSS.search(g)
        if m:
            feats = feats_from(" ".join(GLOSS_TAGS[t.lower()] for t in re.findall(r"[\w-]+", m.group(1))
                                        if t.lower() in GLOSS_TAGS), "", m.group(1))
            if feats:
                found.append(Analysis(m.group(2), pos, feats, src="gloss"))
    if not found:
        for (w, pos) in con.execute("SELECT DISTINCT word, pos FROM defs WHERE lw = ?", (lw,)):
            if w == word or first or w == lw:
                found.append(Analysis(w, pos, {}))
    uniq = {}
    for a in found:
        if a.pos not in ("name", "abbrev", "character", "symbol"):
            uniq.setdefault(a.key(), a)
    result = list(uniq.values()) or [Analysis(word, "", {})]
    if lang == "de":
        # German tables list the past and subjunctive under "ich" only;
        # the 3SG form is always the same (ich war, er war).
        for a in list(result):
            f = a.feats
            if f.get("person") == "1" and f.get("number") == "SG" and (
                    f.get("tense") == "PST" or str(f.get("mood", "")).startswith("SBJV")):
                result.append(Analysis(a.lemma, a.pos, dict(f, person="3")))
    for a in result:
        if a.pos == "noun" and "_gender" not in a.feats:
            g = noun_gender(con, a.lemma)
            if g:
                a.feats["_gender"] = g
    # Readings the forms tables back (with features) before bare entries.
    # An inflected reading (saw: see.PST) before a homonymous lemma (saw, the
    # tool), which is usually the rarer one.
    # But an uninflected function word of its own (German heute, adverb)
    # before a rare inflected homograph (heute, a past form of heuen).
    result.sort(key=lambda a: (a.pos not in UNINFLECTED, not has_feats(a), a.src == "own",
                               a.pos not in ("verb", "noun", "adj", "adv")))
    return result


_genders = {}


def noun_gender(con, lemma):
    """M, F or N from the article of the noun's nominative singular."""
    if lemma not in _genders:
        g = None
        for l, pos, rows in paradigm_rows(con, lemma):
            if pos == "noun":
                for form, tags, extra, _ in rows:
                    if set(tags.split()) >= {"nominative", "singular"} and extra in ("der", "die", "das"):
                        g = {"der": "M", "die": "F", "das": "N"}[extra]
                        break
            if g:
                break
        _genders[lemma] = g
    return _genders[lemma]


def _clean(m):
    m = re.sub(r"\(.*?\)", "", m).strip()
    m = re.sub(r"^(to|a|an|the) ", "", m)
    return re.sub(r"\s+", ".", m)


def meaning(con_src, con_en, lang, lemma, pos):
    """The lemma's English meaning, for the lexical part of the gloss: of
    its first English translations, the one most English entries share
    (German fahren: drive, not the first-listed cart)."""
    if lang == "en":
        return low(lemma)
    forward = []
    for (tw,) in con_src.execute(
            "SELECT t.tword FROM trans t JOIN tsense s USING (sid) WHERE t.lw = ? AND s.word = ? "
            "AND t.tlang = 'en' ORDER BY s.pos != ?, s.ord, t.rowid LIMIT 12", (low(lemma), lemma, pos)):
        for part in re.split(r"\s*[,;/]\s*", tw):
            c = _clean(part)
            if c and c not in forward:
                forward.append(c)
    counts = {}
    if con_en is not None:
        for (w,) in con_en.execute(
                "SELECT s.word FROM trans t JOIN tsense s USING (sid) WHERE t.tlang = ? AND t.tword = ? "
                "AND s.pos = ?", (lang, lemma, pos)):
            c = _clean(w)
            counts[c] = counts.get(c, 0) + 1
    if forward:
        best = max(forward, key=lambda c: (counts.get(c, 0), -forward.index(c)))
        return best
    if counts:
        return max(counts, key=counts.get)
    return low(lemma)


def agree(a, b):
    """Do two analyses share every category both have values for?"""
    for cat in ("case", "number", "gender"):
        x = a.feats.get(cat) or a.feats.get("_" + cat)
        y = b.feats.get(cat) or b.feats.get("_" + cat)
        if x and y and x != y:
            return False
    return True


NOMINAL = ("noun", "name")
UNINFLECTED = ("adv", "prep", "conj", "particle", "intj", "postp")
ADNOMINAL = ("det", "article", "adj", "num")
VERBAL = ("verb", "aux")


def has_feats(a):
    return bool(set(a.feats) - {"_gender", "_article"})


def keep_order(items, chosen):
    ids = {id(x) for x in chosen}
    return [x for x in items if id(x) in ids]


def disambiguate(tokens, lang="en"):
    """tokens: [(word, [Analysis])], best reading first; narrows the lists."""
    # A noun after determiners or adjectives: they agree with it, and the
    # article its paradigm names in front of it (dem Hund) picks the reading.
    for i, (w, an) in enumerate(tokens):
        nouns = [a for a in an if a.pos in NOMINAL]
        j = i - 1
        if not nouns or j < 0 or not any(a.pos in ADNOMINAL for a in tokens[j][1]):
            continue
        nouns = [n for n in nouns if has_feats(n)] or nouns
        while j >= 0 and tokens[j][1] and any(a.pos in ADNOMINAL for a in tokens[j][1]):
            left = [a for a in tokens[j][1] if a.pos in ADNOMINAL]
            named = [n for n in nouns if n.feats.get("_article") == low(tokens[j][0])]
            if named:
                nouns = named
            pairs = [(x, n) for x in left for n in nouns if agree(x, n)]
            if pairs:
                tokens[j] = (tokens[j][0], keep_order(left, [x for x, _ in pairs]))
                nouns = keep_order(nouns, [n for _, n in pairs])
            j -= 1
        tokens[i] = (w, nouns)
    # The first word whose best reading is a verb is the finite verb; the
    # noun phrase before it is the subject (nominative) it agrees with.
    first_verb = next((i for i, (w, an) in enumerate(tokens) if i and an and an[0].pos in VERBAL), None)
    if first_verb is None:
        return
    subject = None
    subject_at = None
    # Verb second: in "Morgen fahren wir" the pronoun after the verb is the
    # subject, and the word before it isn't.
    after = []
    if lang == "de" and first_verb + 1 < len(tokens):
        after = [a for a in tokens[first_verb + 1][1] if a.feats.get("case") == "NOM" and "person" in a.feats]
    for i in range(first_verb if not after else 0):
        w, an = tokens[i]
        nom = [a for a in an if a.feats.get("case") == "NOM"]
        if nom and len(nom) < len(an):
            tokens[i] = (w, nom)
        if tokens[i][1] and (tokens[i][1][0].pos in NOMINAL or "person" in tokens[i][1][0].feats):
            subject, subject_at = tokens[i][1], i
    if after:
        subject, subject_at = after, first_verb + 1
        tokens[subject_at] = (tokens[subject_at][0], after)
    w, an = tokens[first_verb]
    verbs = [a for a in an if a.pos in VERBAL]
    if subject:
        person = {a.feats.get("person", "3") for a in subject}
        number = {a.feats.get("number") for a in subject} - {None}
        fin = [a for a in verbs if a.feats.get("person") in person
               and (not number or a.feats.get("number") in number)]
        if not fin:  # forms tagged with number only (English "ate": past plural)
            fin = [a for a in verbs if "nonfinite" not in a.feats and "person" not in a.feats
                   and (not number or a.feats.get("number") in number)]
        if fin:
            verbs = fin
            # …and the subject agrees back (German sie: 3SG.F, not 3PL).
            numbers = {a.feats.get("number") for a in fin}
            sw, san = tokens[subject_at]
            kept = [a for a in san if a.feats.get("number") in numbers or "number" not in a.feats]
            if kept:
                tokens[subject_at] = (sw, kept)
    finite = [a for a in verbs if has_feats(a) and "nonfinite" not in a.feats and "mood" not in a.feats]
    if not finite and lang == "de" and subject and low(w).endswith("n") and verbs:
        # German 1PL/3PL present = the infinitive, which paradigms list once.
        pl = [a for a in subject if a.feats.get("number", "PL") == "PL" and a.feats.get("person", "3") in ("1", "3")]
        if pl:
            finite = [Analysis(verbs[0].lemma, verbs[0].pos,
                               {"tense": "PRS", "person": pl[0].feats.get("person", "3"), "number": "PL"})]
            tokens[subject_at] = (tokens[subject_at][0], pl)
    tokens[first_verb] = (w, finite or verbs or an)
    # The subject is taken: a later noun phrase that could be NOM or ACC is ACC.
    if subject:
        for i in range(first_verb + 1, len(tokens)):
            if i == subject_at:
                continue
            w, an = tokens[i]
            acc = [a for a in an if a.feats.get("case") != "NOM"]
            if acc and len(acc) < len(an) and any(a.feats.get("case") == "ACC" for a in acc):
                tokens[i] = (w, acc)


def merge(an):
    """Several readings of one word → one gloss, alternatives joined by "/"."""
    if not an:
        return None, {}
    pos_first = an[0].pos
    an = [a for a in an if a.pos == pos_first and a.lemma == an[0].lemma] or an[:1]
    merged = {}
    for cat in ORDER:
        vals = []
        for a in an:
            v = a.feats.get(cat)
            if cat == "person" and v and a.feats.get("number"):
                continue  # joined with number below
            if v and v not in vals:
                vals.append(v)
        if vals:
            merged[cat] = "/".join(vals)
    pn = []
    for a in an:
        if a.feats.get("person") and a.feats.get("number"):
            v = a.feats["person"] + a.feats["number"]
            if v not in pn:
                pn.append(v)
    if pn:
        merged["number"] = "/".join(pn)
        merged.pop("person", None)
    return an[0], merged


def segment(word, lemma):
    """“Kinder”, “Kind” → ("Kind", "er"); no split where the stem changes."""
    lw, ll = low(word), low(lemma)
    stem = ll
    for end in ("en", "ern", "eln", "n", "e"):
        if ll.endswith(end) and len(ll) - len(end) >= 3 and not lw.startswith(ll):
            stem = ll[:-len(end)]
            break
    if lw.startswith(stem) and len(lw) > len(stem) >= 2 and stem != lw:
        return word[:len(stem)], word[len(stem):]
    return word, ""


def gloss_sentence(con, con_en, lang, text):
    words = tokenize(text)
    tokens = []
    for i, w in enumerate(words):
        if re.fullmatch(r"[^\w\s]", w):
            tokens.append((w, []))
        else:
            tokens.append((w, analyses(con, lang, w, first=(i == 0))))
    disambiguate(tokens, lang)
    lines = []
    for w, an in tokens:
        if not an:
            lines.append((w, w))
            continue
        a, feats = merge(an)
        if a.fixed:
            fixed = list(dict.fromkeys(x.fixed for x in an))
            prefix = {re.match(r"[a-z.]*?(?=\.?[A-Z0-9]|$)", f).group(0).rstrip(".") for f in fixed}
            if len(fixed) > 1 and len(prefix) == 1 and all(x.feats for x in an):
                p = prefix.pop()
                cats = ".".join(feats[c] for c in ORDER if c in feats)
                lines.append((w, ".".join(x for x in (p, cats) if x)))
            else:
                lines.append((w, "/".join(fixed)))
            continue
        lex = meaning(con, con_en, lang, a.lemma, a.pos)
        cats = ".".join(feats[c] for c in ORDER if c in feats)
        stem, suffix = segment(w, a.lemma)
        if suffix and cats:
            lines.append((stem + "-" + suffix, lex + "-" + cats))
        elif cats:
            lines.append((w, lex + "." + cats))
        else:
            lines.append((w, lex))
    return lines


def render(pairs, width=100):
    """Two aligned lines per row, wrapped at width."""
    out, top, bottom, used = [], [], [], 0
    for a, b in pairs:
        w = max(len(a), len(b))
        if used and used + w + 2 > width:
            out += ["  ".join(top), "  ".join(bottom), ""]
            top, bottom, used = [], [], 0
        top.append(a.ljust(w))
        bottom.append(b.ljust(w))
        used += w + 2
    if top:
        out += ["  ".join(top).rstrip(), "  ".join(bottom).rstrip()]
    return "\n".join(out)
