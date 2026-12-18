# SPDX-License-Identifier: GPL-3.0-or-later
"""wordbird ipa: IPA for words and sentences, in a chosen dialect.

The phonemes come from espeak-ng, using its voice closest to the dialect
(RP, US English, Castilian, Latin American Spanish, French, Swiss French,
German). For a single English word, Wiktionary's IPA for that variety is
used when the data has it. Dialects espeak-ng has no voice for are derived
from a base voice by rewrite rules for each dialect's best-known features,
listed with each rule below. Those are approximations of an accent, not
transcriptions of a speaker: e.g. "Low German", "Swiss German" and
"Bavarian" give German words as said by someone from there, not the
words of those languages (which are different words, not just sounds).
"""

import re
import shutil
import subprocess
import unicodedata

VOWELS = "aeiouyæøœɑɒɐɔəɘɛɜɞɤɨɪʉʊʌʏɯɵɶɚɝ"
LIQUIDS = "lrɹʁɾjwɥʀ"
NASAL_V = "\u0303"


def low(w):
    return unicodedata.normalize("NFC", w).lower()


# --- Rules -----------------------------------------------------------------------
# Each rule: (regex, replacement), applied in order to each IPA word as espeak
# writes it: stress marks stand right before the vowel (tˈi), so a rule
# looking at a following vowel allows for one ([ˈˌ]?).

def rules(*pairs):
    return [(re.compile(a), b) for a, b in pairs]


V = f"[{VOWELS}]"
C = f"[^{VOWELS}ˈˌː\\s\u0303\u0329]"

ES_CUBAN = rules(
    (rf"s(?={C}|$)", "h"),            # coda /s/ aspirated: los dos [loh doh]
    (r"x", "h"),                       # /x/ glottal: gente [hente]
    (rf"(?<={V})ɾ(?={C}|$)", "l"),     # coda r → l (lambdacism): puerta [pwelta]
    (r"n$", "ŋ"),                      # final n velar: pan [paŋ]
    (rf"(?<={V})ð(?=o$)", ""),         # -ado → -ao: cansado [kansao]
)
ES_COLOMBIAN = rules(
    (r"x", "h"),                       # /x/ glottal in Colombian Spanish
)
ES_MEXICAN = rules()                   # espeak's es-419 voice is Mexican-based (es-mx)

FR_PROVENCAL = rules(
    (r"ɑ̃", "ɑ̃ŋ"), (r"ɔ̃", "ɔ̃ŋ"), (r"ɛ̃", "ɛ̃ŋ"), (r"œ̃", "œ̃ŋ"),  # nasal + [ŋ]: pain [pɛ̃ŋ]
    (r"ʁ", "ʁ"),
)
FR_CANADIAN = rules(
    (r"t(?=[ˈˌ]?[iyjɥ])", "ts"), (r"d(?=[ˈˌ]?[iyjɥ])", "dz"),        # tu dis [tsy dzi]
    (rf"i(?=[ptkbdgfsʃmnlɲ]$)", "ɪ"),                      # laxing in final closed syllables:
    (rf"y(?=[ptkbdgfsʃmnlɲ]$)", "ʏ"),                      # petite [ptsɪt], jupe [ʒʏp]
    (rf"u(?=[ptkbdgfsʃmnlɲ]$)", "ʊ"),                      # route [ʁʊt]
    (r"a$", "ɑ"),                                          # final a back: là [lɑ]
    (r"ɛʁ$", "aɛ̯ʁ"),                                       # père [paɛ̯ʁ]
    (r"ɑ̃", "ã"), (r"ɛ̃", "ẽ"),                              # nasals: an [ã], pain [pẽ]
)
FR_LOUISIANA = rules(
    (r"ʁ", "ɾ"),                                           # apical r
    (r"(?<=[ptkbdgf])ɾ$", ""), (r"(?<=[ptkbdgf])l$", ""),  # final clusters reduced: table [tab]
    (r"wa", "we"),                                         # moi [mwe]
    (r"ɑ̃", "ã"), (r"ɛ̃", "ẽ"),
)
FR_ACADIAN = rules(
    (r"ʁ", "ɾ"),                                           # apical r
    (r"wa", "we"),                                         # moi [mwe]
    (r"ɔ(?=[mn])", "u"),                                   # ouisme: homme [um], bonne [bun]
    (r"k(?=[ˈˌ]?[iyeɛ])", "tʃ"), (r"ɡ(?=[ˈˌ]?[iyeɛ])", "dʒ"),        # quel [tʃɛl], guerre [dʒɛɾ]
)
FR_SWISS = rules()

DE_LOW = rules(
    (r"^ʃt", "st"), (r"^ʃp", "sp"),                        # "s-tolpern über'n s-pitzen S-tein"
    (r"([aɑoɔuʊ]ː?)k$", r"\1x"), (r"([eɛiɪyʏøœ]ː?)k$", r"\1ç"),  # Tag [taːx], Weg [veːç]
    (r"ɑː", "aː"),
)
DE_SWISS = rules(
    (r"ç", "x"),                                           # ich [ɪx]: no [ç]
    (r"[ɾʁ]", "r"),                                        # trilled r
    (r"ɜ$", "ər"), (r"ɐ$", "ər"),                          # Vater [faːtər]
    (r"^ʔ", ""),                                           # no glottal stop
)
DE_BAVARIAN = rules(
    (r"[ɾʁ]", "r"),                                        # trilled r
    (r"ən$", "n̩"),                                        # machen [maxn̩]
    (r"ɜ$", "ɐ"),                                          # Vater [faːtɐ]
    (r"(?<=[^ˈˌ])ə$", ""),                                 # final e dropped: Kirche [kɪrç]
    (r"ɔ[ʏø]", "ɔɪ"),                                      # Leute [lɔɪt]
)

# lang → [(key, name, espeak voice, rules, aliases, Wiktionary tags)]
DIALECTS = {
    "en": [
        ("rp", "Received Pronunciation (British)", "en-gb-x-rp", [],
         ("received", "received-pronunciation", "uk", "gb", "british"), ("Received-Pronunciation", "UK", "British")),
        ("us", "Standard US English (General American)", "en-us", [],
         ("general-american", "ga", "american", "usa"), ("General-American", "US", "GenAm")),
    ],
    "es": [
        ("castilian", "Castilian Spanish (Spain)", "es", [], ("castillian", "spain", "es-es", "peninsular"), ()),
        ("mexican", "Mexican Spanish", "es-419", ES_MEXICAN, ("mexico", "mx", "es-mx"), ()),
        ("cuban", "Cuban Spanish", "es-419", ES_CUBAN, ("cuba", "cu", "caribbean"), ()),
        ("colombian", "Colombian Spanish (Bogotá)", "es-419", ES_COLOMBIAN, ("colombia", "co", "bogota"), ()),
    ],
    "fr": [
        ("metropolitan", "Metropolitan French (Paris)", "fr-fr", [], ("france", "paris", "standard", "fr-fr"), ()),
        ("provencal", "Provençal (Southern, Midi) French", "fr-fr", FR_PROVENCAL,
         ("provençal", "midi", "southern", "occitan"), ()),
        ("swiss", "Swiss French", "fr-ch", FR_SWISS, ("switzerland", "ch", "fr-ch", "romand"), ()),
        ("canadian", "Canadian (Québec) French", "fr-fr", FR_CANADIAN, ("quebec", "québécois", "ca", "fr-ca"), ()),
        ("louisiana", "Louisiana (Cajun) French", "fr-fr", FR_LOUISIANA, ("cajun", "la", "louisianan"), ()),
        ("acadian", "Acadian French", "fr-fr", FR_ACADIAN, ("acadia", "acadie", "maritimes"), ()),
    ],
    "de": [
        ("standard", "Standard German", "de", [], ("hochdeutsch", "germany", "de-de"), ()),
        ("low", "Low German (Northern) accent", "de", DE_LOW, ("low-german", "northern", "plattdeutsch", "nds"), ()),
        ("swiss", "Swiss German accent (Swiss Standard German)", "de", DE_SWISS,
         ("swiss-german", "schweiz", "ch", "gsw"), ()),
        ("bavarian", "Bavarian accent", "de", DE_BAVARIAN, ("bayrisch", "bairisch", "bar", "austrian"), ()),
    ],
}

# Words whose orthography a rule needs: French final e is pronounced in the Midi.
def provencal_schwa(word, ipa):
    w = low(word)
    if re.search(r"[^aeiouéèêy]e(s|nt)?$", w) and not ipa.endswith("ə") and len(w) > 2:
        return ipa + "ə"                                  # table [tablə], belle [bɛlə]
    return ipa


def swiss_length(word, ipa):
    w = low(word)
    if re.search(r"(ée|(?<![qg])ue|ie|ées|(?<![qg])ues|ies)$", w) and not ipa.endswith("ː"):
        return ipa + "ː"                                  # aimée [ɛmeː] vs aimé [ɛme]
    return ipa


def swiss_ig(word, ipa):
    if low(word).endswith("ig") and re.search(r"ɪ[çx]$", ipa):
        return ipa[:-1] + "k"                             # zwanzig [tsvantsɪk]
    return ipa


ORTHO = {("fr", "provencal"): provencal_schwa, ("fr", "swiss"): swiss_length, ("de", "swiss"): swiss_ig}


def find_dialect(lang, name):
    name = low(name).replace(" ", "-").replace("_", "-")
    for d in DIALECTS.get(lang, []):
        if name == d[0] or name in d[4]:
            return d
    return None


def espeak(text, voice):
    exe = shutil.which("espeak-ng")
    if not exe:
        return None
    r = subprocess.run([exe, "-q", "--ipa", "-v", voice, text], capture_output=True, text=True)
    out = r.stdout.strip()
    out = re.sub(r"\([a-z-]+\)", "", out)      # espeak's language-switch marks: (en)…(fr)
    out = re.sub(r"(?<=\S)-(?=\s|$)", "", out)  # its marks on unstressed function words: la-
    return re.sub(r"\s+", " ", out).strip() or None


def stress_to_onset(word, lang="en"):
    """espeak puts ˈ before the vowel; IPA convention, before the syllable:
    before the consonant in front of the vowel, or before two that make an
    onset (tr, pl; in English and German also st, sp, ʃt)."""
    out = []
    for ch in word:
        if ch in "ˈˌ" and out:
            j = len(out)
            if out[j - 1] not in VOWELS and out[j - 1] not in "ˈˌː. ̃":
                j -= 1
                if j and out[j - 1] not in VOWELS and out[j - 1] not in "ˈˌː. ̃" and (
                        out[j] in LIQUIDS or (lang in ("en", "de") and out[j - 1] in "sʃ")):
                    j -= 1
                if j and out[j] in "sʃʒz" and out[j - 1] in "td":  # ts, tʃ, dʒ: one sound
                    j -= 1
            out.insert(j, ch)
        else:
            out.append(ch)
    return "".join(out)


def apply(lang, dialect, words, ipa_words):
    ortho = ORTHO.get((lang, dialect[0]))
    aligned = len(words) == len(ipa_words)
    out = []
    for i, w in enumerate(ipa_words):
        for rx, rep in dialect[3]:
            w = rx.sub(rep, w)
        if ortho and aligned:
            w = ortho(words[i], w)
        out.append(stress_to_onset(w, lang))
    return out


def wiktionary_ipa(con, word, tags):
    """A single word's Wiktionary IPA for a variety, by its tags."""
    if con is None or not tags:
        return None
    rows = con.execute("SELECT ipa, src FROM pron WHERE lw = ? AND src LIKE 'wiktionary%'", (low(word),)).fetchall()
    for ipa, src in rows:
        if any(t in src for t in tags) and ipa.startswith("/"):
            return ipa.strip("/")
    return None


def transcribe(lang, dialect, text, con=None):
    """IPA for text in a dialect (None: the language's espeak voice)."""
    words = re.findall(r"\w+(?:['’-]\w+)*", text)
    if dialect is None:
        out = espeak(text, lang)
        return (" ".join(stress_to_onset(w, lang) for w in out.split()) if out else None), "espeak-ng"
    if len(words) == 1:
        w = wiktionary_ipa(con, words[0], dialect[5])
        if w:
            return w, "Wiktionary"
    out = espeak(text, dialect[2])
    if not out:
        return None, None
    ipa_words = out.split()
    src = "espeak-ng " + dialect[2] + (" + rules" if dialect[3] or (lang, dialect[0]) in ORTHO else "")
    return " ".join(apply(lang, dialect, words, ipa_words)), src
