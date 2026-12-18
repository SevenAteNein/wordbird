# wordbird: what wordhippo.com answers (synonyms, antonyms, definitions,
# rhymes, sentences, translations, pronunciations, a word finder), from
# open data installed locally. See README.md beside this file.
#
#   pkgs.callPackage ./path/to/wordbird { }                      # en + de
#   pkgs.callPackage ./path/to/wordbird { languages = [ "en" ]; }
# or, from this repo's flake: packages.<system>.default / overlays.default
{
  lib,
  stdenv,
  stdenvNoCC,
  callPackage,
  makeWrapper,
  python3,
  espeak-ng,
  piper-tts,
  pipewire,
  alsa-utils,
  poppler-utils,
  typst,
  languages ? [ "en" "de" ],
}:

let
  # espeak-ng without MBROLA: wordbird only needs its IPA and its own voices,
  # and the MBROLA voices would add several hundred MB.
  espeak = espeak-ng.override { mbrolaSupport = false; };
  data = callPackage ./data.nix { inherit languages; espeak-ng = espeak; };
  # Piper without its training and web-server extras (torch, lightning,
  # flask ...): only what speaking needs.
  piper = piper-tts.override {
    withTrain = false;
    withHTTP = false;
    withAlignment = false;
  };
in
stdenvNoCC.mkDerivation {
  pname = "wordbird";
  version = "1.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [ (lib.fileset.fileFilter (f: f.hasExt "py") ./.) ./README.md ];
  };

  nativeBuildInputs = [ makeWrapper ];

  installPhase = ''
    runHook preInstall
    install -Dm644 *.py -t $out/share/wordbird
    install -Dm644 README.md $out/share/doc/wordbird/README.md
    makeWrapper ${python3.interpreter} $out/bin/wordbird \
      --add-flags "-I $out/share/wordbird/wordbird.py" \
      --prefix WORDBIRD_DATA : ${data} \
      --suffix PATH : ${lib.makeBinPath ([ espeak piper poppler-utils typst ] ++ lib.optionals stdenv.hostPlatform.isLinux [ pipewire alsa-utils ])}
    runHook postInstall
  '';

  passthru = {
    inherit data piper;
    # The downloaded archives, for system.extraDependencies (see data.nix).
    inherit (data) sources;
  };

  meta = {
    description = "Thesaurus, dictionary, rhymes, sentences, translations and word finder from local open data";
    license = lib.licenses.gpl3Plus;
    mainProgram = "wordbird";
    platforms = lib.platforms.unix;
  };
}
