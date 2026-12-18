# wordhippo

A command-line answer to what [wordhippo.com](https://www.wordhippo.com)
answers (synonyms, antonyms, definitions, rhymes, example sentences,
translations, pronunciations, a word finder) from open data installed on
this machine. WordHippo itself can't be installed and isn't scraped: no
request leaves the machine. Its answers therefore differ from the site's,
and are as good as the sources below.

```
wordhippo syn happy                 synonyms       (syn, synonym)
wordhippo ant happy                 antonyms       (ant, antonym)
wordhippo def cheese                definitions    (def, definition)
wordhippo rh orange                 rhymes         (rh, rhyme)
wordhippo sen serendipity           sentences      (sen, sentence)
wordhippo pron hippopotamus         IPA, then spoken (pron, pronunciation)
wordhippo trans de cheese           translation    (trans, translation)
wordhippo find sw hipp              word finder (kinds below)

wordhippo de def käse               German definitions of Käse
wordhippo de syn schön              German synonyms
wordhippo de trans af käse          Käse in Afrikaans
wordhippo de find cw k?se           German crossword pattern
```

A language code may come first; it defaults to `en`. For `trans` the code
after `trans` is the target language. Words are matched without regard to
case (`käse` finds Käse). Several words make a phrase: `wordhippo syn ice cream`.

Options: `-a` shows everything instead of the first few senses or words;
`-n N` shows N per group; `-q` makes `pron` print the IPA without speaking.
`wordhippo langs` lists the installed languages and voices.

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
language. `WORDHIPPO_VOICE=<name>` skips the question; without a terminal
the default is used.

The voices come from `modules/sys-ai/nlp/tts/<lang>/` in this config: Piper
models installed into `/run/current-system/sw/share/piper-voices`. wordhippo
also looks in `~/.local/share/piper-voices` and in `$WORDHIPPO_VOICES` (a
`:`-separated list): a voice is a `<name>.onnx` with its `<name>.onnx.json`.

## Data and licences

wordhippo's own code (the Python scripts and the Nix files) is free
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

Sizes: the built databases are about 0.95 GB (English) and 0.37 GB
(German); about a fifth of each is Tatoeba's sentences and their search
index, most of the English rest Wiktionary's translation tables. The
downloads kept for rebuilds (below) add 0.9 GB. Building takes one to
two minutes per language. Inflected forms ("mice", "Häuser") are stored
only as pointers to their lemma, whose entry wordhippo then shows.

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

Translations into a language need no data for it: `wordhippo trans af cheese`
already works from the English Wiktionary. Data for a language adds its
definitions, synonyms, rhymes, sentences and word finder, and translations
from it.

To try a database without rebuilding, put `<lang>.sqlite` in
`~/.local/share/wordhippo/` or a folder named in `$WORDHIPPO_DATA`.

## Files

- `wordhippo.py`: the program (Python standard library only).
- `build_data.py`: turns the sources into `<lang>.sqlite`; run by Nix.
- `data.nix`: the sources, their hashes, one build per language.
- `default.nix`: the package; puts espeak-ng and Piper on the program's PATH.
