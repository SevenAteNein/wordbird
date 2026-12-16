{
  description = "wordhippo: WordHippo's answers (synonyms, definitions, rhymes, translations ...) from open data installed locally";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in {
      # `nix run github:SevenAteNein/wordhippo -- def cheese`
      # Other languages: (pkgs.callPackage ./. { languages = [ "en" "de" "fr" ]; })
      packages = forAll (pkgs: rec {
        wordhippo = pkgs.callPackage ./. { };
        default = wordhippo;
      });
      overlays.default = final: prev: { wordhippo = final.callPackage ./. { }; };
    };
}
