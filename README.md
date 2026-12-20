# wordbird

*(At one point, known as simply "wordhippo": `nix run github:SevenAteNein/wordbird -- def cheese`. The old repository address still redirects here, nevertheless.)*

Inspired by my favourite online thesaurus, [wordhippo.com](https://www.wordhippo.com),
wordbird is a command-line tool that provides synonyms, antonyms, definitions, rhymes, example sentences,
translations, pronunciations, and lexemes from open data installed on
this machine. WordHippo itself can't be installed as a local database and isn't scraped out of respect
to its makers. (Take note, machine learning colleagues.) No queries pull remote information — everything is offline.
Naturally, wordbird's answers differ from the inspiring site's,
but are nevertheless as good as the sources which informed them below.

```
wordbird syn happy                 synonyms       (syn, synonym)
wordbird ant happy                 antonyms       (ant, antonym)
wordbird def cheese                definitions    (def, definition)
wordbird rh orange                 rhymes         (rh, rhyme)
wordbird sen serendipity           sentences      (sen, sentence)
wordbird pron hippopotamus         IPA, then spoken (pron, pronunciation)
wordbird trans de cheese           translation    (trans, translation)
wordbird lemma mouse               a lemma's forms (lemma, forms, inflections)
wordbird find sw hipp              word finder (kinds below)
wordbird gloss The mice ate it.    interlinear gloss (Leipzig Glossing Rules)
wordbird fr ipa la petite table     IPA; asks which French (or --dialect NAME / all)
wordbird de translate-deep en Brief.pdf   machine translation of text or a file
wordbird binary hello              binary; wordbird morse hello: Morse

wordbird de def käse               German definitions of Käse
wordbird de syn schön              German synonyms
wordbird de trans af käse          Käse in Afrikaans
wordbird de find cw k?se           German crossword pattern
```

A language code may come first; it defaults to `en`. For `trans` the code
after `trans` is the target language. Words are matched without regard to
case (`käse` finds Käse). Several words make a phrase: `wordbird syn ice cream`.

Options: `-a` shows everything instead of the first few senses or words;
`-n N` shows N per group; `-q` makes `pron` print the IPA without speaking.
`wordbird langs` lists the installed languages and voices.

### Forms of a lemma

`lemma` lists every form Wiktionary records for a lemma, per part of
speech: the lemma's first meanings, then a table of form (with article or
pronoun where the entry gives one), its grammatical function (Wiktionary's
tags: *dative plural*, *present*, *comparative* …) and its definition. That
is the gloss of the form's own entry ("Dativ Plural des Substantivs Haus",
"plural of mouse"), or, for forms with a meaning of their own such as
diminutives (Häuschen), that meaning.

```
wordbird de lemma Haus      das Haus, die Häuser, des Hauses … Häuschen
wordbird de lemma ging      “ging” is a form of “gehen”, then gehen's table
wordbird lemma good         better, best …
```

Given a form, it shows the lemma's table. A word that is a lemma itself and
also a form of others (Haus is also a form of Hau and hausen) shows its own
table and names the others. "be" means be, not BE; case is ignored only when
just one spelling exists.

### Deep translation (TranslateGemma)

```
wordbird translate-deep de "The cat sat on the mat."     text (or piped in)
wordbird de translate-deep en Bericht.docx               → Bericht.en.docx
wordbird translate-deep fr paper.tex                     → paper.fr.tex
wordbird translate-deep es scan.pdf -o escaneo.pdf       → escaneo.pdf
```

`translate-deep` (also: deep) translates with Google's
[TranslateGemma](https://ollama.com/library/translategemma), run locally
by Ollama (computah's `services.ollama`), in the prompt format the model
was trained on, paragraph by paragraph. Unlike `trans`, which looks words
up, it translates sentences and documents. The source language is the code
before the command (default en), the target the one after it.

The model isn't in the package. The first time, wordbird asks whether to
download it into Ollama (`[J/N]`); without a terminal it says how instead.
The default is **translategemma:12b** (8.1 GB): it fits in the RX 9070 XT's
16 GB with room for long passages, and translates clearly better than the
4b; the 27b (17 GB) doesn't fit in VRAM and would run partly on the CPU.
`--model translategemma:27b` or `WORDBIRD_TRANSLATE_MODEL` picks another;
`OLLAMA_HOST` another server.

Files come back as the same kind, next to the original as
`<name>.<lang>.<ext>` (or where `-o` says):

- **.tex**: only prose is translated. Commands and macros (the document's
  own too), their arguments, math (`$…$`, `\[…\]`, equation, align …),
  comments, verbatim and code environments, labels, references and
  citations stay as they are; the arguments of prose commands
  (`\section`, `\caption`, `\emph`, `\textbf`, `\footnote`, `\item`,
  `\href`'s text …) are translated. Inside a paragraph, kept pieces travel
  as numbered tags so the sentence is translated whole; if the model loses
  one, that paragraph is translated piece by piece instead.
- **.docx**: every paragraph of the body, headers, footers, footnotes and
  comments, in its paragraph style. Formatting of single words inside a
  paragraph (one bold word) is not carried over.
- **.pdf**: a PDF can't be edited in place, so its text is read page by page
  (pdftotext), translated, and set as a new PDF with the same page breaks
  (typst). The original's layout, images and fonts are not kept.
- **.txt**, **.md**: paragraph by paragraph.

### IPA by dialect

`ipa` (also: phonetic, transcribe) transcribes a word or a sentence. For
English, Spanish, French and German it first asks which variety; `--dialect
NAME` (or `WORDBIRD_DIALECT`) answers in advance, `--dialect all` lists every
one, and without a terminal the first is used.

| language | dialects (name for --dialect) | how |
|---|---|---|
| en | `rp` Received Pronunciation, `us` Standard US English | Wiktionary's RP / General American IPA for single words; else espeak-ng `en-gb-x-rp` / `en-us` |
| es | `castilian`, `mexican`, `cuban`, `colombian` | espeak-ng `es` (Castilian: θ, ʎ) and `es-419` (Mexican-based: seseo, yeísmo); Cuban adds coda s → h, x → h, coda r → l, final n → ŋ, -ado → -ao; Colombian (Bogotá) x → h |
| fr | `metropolitan`, `provencal`, `swiss`, `canadian`, `louisiana`, `acadian` | espeak-ng `fr-fr` / `fr-ch`; Provençal (Midi) adds pronounced final e and nasal vowels with [ŋ]; Swiss lengthens -ée, -ie, -ue; Canadian affricates t, d before i, y (tsi, dzi), laxes i, y, u in closed final syllables, backs final a, fronts the nasals, père → [paɛ̯ʁ]; Louisiana and Acadian use an apical r, oi → [we]; Louisiana drops final -tre, -ble; Acadian has o → u before nasals (homme [um]) and k, g → tʃ, dʒ before front vowels |
| de | `standard`, `low`, `swiss`, `bavarian` | espeak-ng `de`; Low (Northern): st-, sp- as [st], [sp], final -g as [x], [ç], long [aː]; Swiss: no [ç] (ich [ɪx]), -ig [ɪk], trilled r, -er [ər], no glottal stop; Bavarian: trilled r, -en [n̩], -er [ɐ], final e dropped, eu [ɔɪ] |

The rule-made dialects are approximations of an accent's best-known
features, not transcriptions of a speaker; and "Low German", "Swiss German"
and "Bavarian" give German words as said by someone from there, not the
words of those languages. Other languages get espeak-ng's voice for them,
without a question. Stress marks stand before the syllable, as IPA has it.

### Interlinear glosses

```
$ wordbird de gloss Die Kinder spielen im Garten.
  Die         Kind-er       spielen       im                 Garten
  the.NOM.PL  child-NOM.PL  play.PRS.3PL  in.the.M/N.DAT.SG  garden.DAT.SG
```

`gloss` (also: interlinear) writes a morphosyntactic gloss following the
Leipzig Glossing Rules: the lexical meaning in lower case, grammatical
categories as capitals (NOM, PL, 3SG, PST …), a hyphen where the word
splits into stem and ending, a period where it doesn't (house.DAT.PL for
Häusern), and a legend of the abbreviations used. The lexical part is the
lemma for English; for other languages it is the lemma's English
translation, picking among the first ones listed the one most English
entries share.

Each word's readings come from the forms tables (`lemma`), from glosses
like "simple past of see", and from a small built-in table of articles,
pronouns and contractions (im = in.the.DAT.SG). Determiners and adjectives
are then matched with their noun (and the article a noun's table names:
dem Hund → DAT), a noun phrase before the verb is taken as the subject
(NOM), in German also a pronoun just after it (verb second), and the verb
is matched with the subject in person and number. Ambiguities that remain
are shown with "/" (woman.GEN/DAT.SG). It is a dictionary at work, not a
parser: it knows no valency and no word order beyond that, so check it.

### Binary and Morse code

```
wordbird binary Käse                01001011 11000011 10100100 01110011 01100101
wordbird binary 01001000 01101001   Hi          (binary in: decoded; -d forces it)
wordbird morse SOS help             ... --- ... / .... . .-.. .--.
wordbird morse -s SOS               … and plays it (-o sos.wav saves it instead)
wordbird morse ... --- ...          sos         (Morse in: decoded)
echo text | wordbird binary         either reads standard input
```

Binary is the text's UTF-8 bytes, eight bits each, so ä takes two groups.
Morse uses the ITU alphabet plus the usual codes for ä, ö, ü, ß, é, ñ …;
letters separated by spaces, words by ` / `. The tones are a 650 Hz sine at
18 words per minute (`--wpm N` changes that), played by whichever of
pw-play, paplay, aplay, afplay or sox's play is installed.

### Word finder

| kind | also | entry |
|---|---|---|
| `sw` | `starting-with` | the start: `hipp` |
| `ew` | `ending-with` | the end: `ology` |
| `exact` | `cont-exact`, `exactly`, `containing-exactly` | letters in that order: `ppo` |
| `cont` | `containing`, `with-letters`, `wletters`, `w-letters`, `containing-letters`, `containing-the-letters` | letters in any order: `xqz` |
| `scrab` | `scrabble` | a rack of letters, `?` = blank tile; words sorted by Scrabble score |
| `wwf` | `words-with-friends`, `with-friends` | as `scrab`, with Words With Friends scores |
| `cw` | `crossword`, `codeword` | a pattern, `?` or `_` for unknown letters: `c?t`, `c_t` |

The English finder uses the ENABLE word list, not the official Scrabble
dictionaries (TWL, Collins, OSPD), which are copyrighted; so a word ENABLE
lacks is missing, and a few it has aren't allowed in tournament Scrabble.
Only the tile values come from the games.

### Pronunciation

`pron` prints the word's IPA (CMUdict for English, Wiktionary, else
espeak-ng), then lists the speech-synthesis voices installed for the
language and asks which should speak it. Enter takes the default (HAL 9000
for English); `espeak-ng` is always offered as well and speaks every
language. `WORDBIRD_VOICE=<name>` skips the question; without a terminal
the default is used.

The voices come from `modules/sys-ai/nlp/tts/<lang>/` in this config: Piper
models installed into `/run/current-system/sw/share/piper-voices`. wordbird
also looks in `~/.local/share/piper-voices` and in `$WORDBIRD_VOICES` (a
`:`-separated list): a voice is a `<name>.onnx` with its `<name>.onnx.json`.

## Data and licences

wordbird's own code (the Python scripts and the Nix files) is free
software under the GNU General Public License, version 3 or (at your
option) any later version (GPL-3.0-or-later); see `LICENSE`. The data it is built from keeps the
licences in the table below.

Built once per language by `build_data.py` into `<lang>.sqlite`
(`data.nix`); every source is downloaded by Nix with a fixed hash.

| what | source | licence |
|---|---|---|
| definitions, synonyms, antonyms, translations, IPA (English) | English Wiktionary, extracted by [wiktextract](https://github.com/tatuylonen/wiktextract) at [kaikki.org](https://kaikki.org/dictionary/English/) | CC BY-SA 4.0 and GFDL |
| the same (German, in German) | German Wiktionary, [kaikki.org](https://kaikki.org/dictionary/rawdata.html) `de-extract` | CC BY-SA 4.0 and GFDL |
| English definitions, synonyms, antonyms | [WordNet 3.0](https://wordnet.princeton.edu) (nixpkgs `wordnet`) | WordNet 3.0 licence (BSD-like) |
| English IPA and rhymes | [CMUdict](https://github.com/cmusphinx/cmudict) | BSD 2-clause |
| IPA and rhymes for other languages, and English words CMUdict lacks | [espeak-ng](https://github.com/espeak-ng/espeak-ng) phonemes, computed at build time | GPL-3.0 (the program; its output is not covered) |
| example sentences | [Tatoeba](https://tatoeba.org) per-language exports; Wiktionary usage examples when Tatoeba has none | CC BY 2.0 FR (Tatoeba) |
| word finder (English) | [ENABLE](https://github.com/dolph/dictionary) (`enable1.txt`) | public domain |
| word finder (other languages) | the Wiktionary headwords | CC BY-SA 4.0 |

Wiktionary and Tatoeba require attribution: the texts come from their
contributors. Don't publish the built databases without it.

Translations take the first route that gives an answer: the source word's
own translation table; entries of the target language that translate to it;
then, for two non-English languages, through English (shown as
"via English …"). So `de trans af käse` uses the German Wiktionary's own
Afrikaans translation of Käse.

Rhymes are words with the same sounds from the last stressed vowel on
(CMUdict for English, espeak-ng's IPA otherwise), grouped by syllables.
Should espeak-ng's library fail to load during the build, the build says
so and takes the rhymes from the IPA Wiktionary gives for lemmas instead.

German synonyms include the German Wiktionary's "Sinnverwandte Wörter"
(closely related words), which is where it lists most of what WordHippo
would call synonyms (schnell: flink, rasch, zügig …).

Sizes: the built databases are about 1.0 GB (English) and 0.5 GB
(German); about a fifth of each is Tatoeba's sentences and their search
index, most of the English rest Wiktionary's translation tables; the
forms tables for `lemma` take about 0.1 GB each, compressed. The
downloads kept for rebuilds (below) add 0.9 GB. Building takes two to
three minutes per language. Inflected forms ("mice", "Häuser") get no
entries of their own: wordbird shows their lemma's.

### When a download fails with "hash mismatch"

kaikki.org and Tatoeba publish only their latest export under each URL and
replace it every few weeks (Tatoeba weekly). The hashes in `data.nix` pin
the exports they were written for. The system keeps those downloads in the
Nix store (`system.extraDependencies` in `modules/non-nix-apps.nix`), so
rebuilds reuse them; only a fresh install, or a store from which they were
deleted, has to download again, and then gets a newer file. Fix: run

```
nix store prefetch-file <the URL from the error>
```

and put the printed hash in `data.nix`.

### Adding a language

1. In `data.nix`, add an entry to `catalogue`, e.g. French:

   ```nix
   fr = {
     wiktionary = kaikki "downloads/fr/fr-extract.jsonl.gz" "sha256-…";  # French glosses
     tatoeba = tatoeba "fra" "sha256-…";                                    # ISO 639-3 code
     espeakVoice = "fr-fr";                                                 # espeak-ng --voices
     args = [ ]; extra = [ ];
     sources = "French Wiktionary via kaikki.org (CC BY-SA 4.0), Tatoeba (CC BY 2.0 FR), espeak-ng";
   };
   ```

   Native extracts (glosses in the language itself) are listed on
   [kaikki.org's raw data page](https://kaikki.org/dictionary/rawdata.html)
   (cs, de, el, es, fr, id, it, ja, ko, ku, ms, nl, pl, pt, ru, th, zh …).
   For any other language use the English Wiktionary's file, with English
   glosses: `kaikki "Afrikaans/kaikki.org-dictionary-Afrikaans.jsonl.gz" …`
   (the language's English name, as on [kaikki.org](https://kaikki.org/dictionary/)).
   Get each hash with `nix store prefetch-file <url>`.
2. Add the code to `languages` where `modules/non-nix-apps.nix` calls the
   package: `languages = [ "en" "de" "fr" ];`.
3. Optionally, a voice: a module `modules/sys-ai/nlp/tts/<lang>/default.nix`
   like the `en-us` one.

Translations into a language need no data for it: `wordbird trans af cheese`
already works from the English Wiktionary. Data for a language adds its
definitions, synonyms, rhymes, sentences and word finder, and translations
from it.

To try a database without rebuilding, put `<lang>.sqlite` in
`~/.local/share/wordbird/` or a folder named in `$WORDBIRD_DATA`.

## Files

- `wordbird.py`: the program (Python standard library only).
- `codes.py`: binary and Morse code.
- `gloss.py`: interlinear glosses.
- `ipa.py`: IPA by dialect.
- `deep.py`: translation with TranslateGemma (Ollama), and of .tex, .docx, .pdf files.
- `build_data.py`: turns the sources into `<lang>.sqlite`; run by Nix.
- `data.nix`: the sources, their hashes, one build per language.
- `default.nix`: the package; puts espeak-ng, Piper, pdftotext and typst on the program's PATH.
