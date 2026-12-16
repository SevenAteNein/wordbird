# wordhippo's data: one SQLite database per language, built from open data
# that Nix downloads here with fixed hashes. Nothing is fetched at runtime.
# README.md (beside this file) lists the sources and their licences, and
# says how to add a language.
{
  lib,
  stdenv,
  fetchurl,
  runCommand,
  python3,
  espeak-ng,
  wordnet,
  languages ? [ "en" "de" ],
}:

let
  # kaikki.org and Tatoeba publish only their latest export under each URL
  # and replace it every few weeks (Tatoeba weekly). The hashes pin the
  # exports these were written for; once a newer one is out, a build that
  # has to download again stops with "hash mismatch". Then fetch the new
  # file's hash with
  #   nix store prefetch-file <url>
  # and put it here. The module keeps the downloads in the Nix store
  # (system.extraDependencies), so a rebuild only needs them again on a
  # fresh install or after they were deleted by hand.
  kaikki = path: hash: fetchurl { url = "https://kaikki.org/dictionary/${path}"; inherit hash; };
  tatoeba = code: hash: fetchurl {
    url = "https://downloads.tatoeba.org/exports/per_language/${code}/${code}_sentences.tsv.bz2";
    inherit hash;
  };

  # WordNet 3.0's database files, from the source tarball nixpkgs' `wordnet`
  # builds from (so its Tcl/Tk browser needn't be built).
  wordnetDict = runCommand "wordnet-3.0-dict" { } ''
    tar xjf ${wordnet.src}
    cp -r WordNet-3.0/dict $out
  '';

  # CMUdict and ENABLE: pinned commits, so these never change.
  cmudict = fetchurl {
    url = "https://raw.githubusercontent.com/cmusphinx/cmudict/74790861f652b15e4ac49015a90074ad62a27690/cmudict.dict";
    hash = "sha256-gZF4Q8f0TOKwlKxjhzwsekz4AgQHksRVujykBokcPSI=";
  };
  enable = fetchurl {
    url = "https://raw.githubusercontent.com/dolph/dictionary/233d25a56b9ac8bef906916ccf091a976995cce0/enable1.txt";
    hash = "sha256-PxYTAiBkVpLtSccTTiShhQTCylWzwBL3KQ4+d8Y7Gok=";
  };

  # One entry per language. `wiktionary` is a wiktextract file: kaikki's
  # per-language file from the English Wiktionary (English glosses), or a
  # native extract from that language's own Wiktionary (glosses in that
  # language), as for German. `args` adds language-specific sources.
  catalogue = {
    en = {
      wiktionary = kaikki "English/kaikki.org-dictionary-English.jsonl.gz"
        "sha256-TQO2y6KDdEdWxX/2YcLGy/40/Pj/UTqWZXbPfZfpGpk=";
      tatoeba = tatoeba "eng" "sha256-lfOiHREuzUqQ9RaRIAVGBxZfw8hETzJHqS5uSj62cnI=";
      espeakVoice = "en-us";
      args = [
        "--wordnet" "${wordnetDict}"
        "--cmudict" cmudict
        "--wordlist" enable
      ];
      extra = [ cmudict enable ];
      sources = "English Wiktionary via kaikki.org (CC BY-SA 4.0), WordNet 3.0, CMUdict, ENABLE, Tatoeba (CC BY 2.0 FR), espeak-ng";
    };
    de = {
      wiktionary = kaikki "downloads/de/de-extract.jsonl.gz"
        "sha256-OepVmDTky80vHMaGA3/G3cRZDymvlP0UMpIUatm/JMU=";
      tatoeba = tatoeba "deu" "sha256-fICBeLZaJXoKJr9NBjs/Cs4PeiGIVCtttOzTCljUyI8=";
      espeakVoice = "de";
      # The German Wiktionary's "Sinnverwandte Wörter" (coordinate_terms in
      # the extract) are what WordHippo lists as synonyms.
      args = [ "--related-as-synonyms" ];
      extra = [ ];
      sources = "German Wiktionary via kaikki.org (CC BY-SA 4.0), Tatoeba (CC BY 2.0 FR), espeak-ng";
    };
  };

  build = code:
    let l = catalogue.${code} or (throw "wordhippo: no data recipe for language '${code}' (pkgs/wordhippo/data.nix)");
    in runCommand "wordhippo-data-${code}" {
      nativeBuildInputs = [ python3 ];
      passthru.sources = [ l.wiktionary l.tatoeba ] ++ l.extra;
    } ''
      mkdir -p $out
      python3 -I ${./build_data.py} \
        --lang ${code} --out $out/${code}.sqlite \
        --wiktionary ${l.wiktionary} \
        --tatoeba ${l.tatoeba} \
        --espeak-lib ${espeak-ng}/lib/libespeak-ng${stdenv.hostPlatform.extensions.sharedLibrary} \
        --espeak-voice ${l.espeakVoice} \
        ${lib.escapeShellArgs l.args} \
        --meta ${lib.escapeShellArg "sources=${l.sources}"}
    '';

  perLanguage = lib.genAttrs languages build;
in
runCommand "wordhippo-data" {
  passthru = {
    languages = perLanguage;
    sources = lib.concatMap (d: d.sources) (lib.attrValues perLanguage);
  };
} ''
  mkdir -p $out
  ${lib.concatMapStringsSep "\n" (d: "ln -s ${d}/*.sqlite $out/") (lib.attrValues perLanguage)}
''
