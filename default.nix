# wordhippo: what wordhippo.com answers (synonyms, antonyms, definitions,
# rhymes, sentences, translations, pronunciations, a word finder), from
# open data installed locally. See README.md beside this file.
#
#   pkgs.callPackage ./path/to/wordhippo { }                     # en + de
#   pkgs.callPackage ./path/to/wordhippo { languages = [ "en" ]; }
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
  languages ? [ "en" "de" ],
}:

let
  # espeak-ng without MBROLA: wordhippo only needs its IPA and its own voices,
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
  pname = "wordhippo";
  version = "1.0";

  src = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [ ./wordhippo.py ./build_data.py ./README.md ];
  };

  nativeBuildInputs = [ makeWrapper ];

  installPhase = ''
    runHook preInstall
    install -Dm644 wordhippo.py build_data.py -t $out/share/wordhippo
    install -Dm644 README.md $out/share/doc/wordhippo/README.md
    makeWrapper ${python3.interpreter} $out/bin/wordhippo \
      --add-flags "-I $out/share/wordhippo/wordhippo.py" \
      --prefix WORDHIPPO_DATA : ${data} \
      --suffix PATH : ${lib.makeBinPath ([ espeak piper ] ++ lib.optionals stdenv.hostPlatform.isLinux [ pipewire alsa-utils ])}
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
    mainProgram = "wordhippo";
    platforms = lib.platforms.unix;
  };
}
