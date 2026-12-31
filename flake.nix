{
  description = "shiroinock's agent plugins: tools that ship with them";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "aarch64-darwin"
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      # Tools `shot-annotate publish` runs: OCR (Japanese + English) and git.
      runtimeTools = pkgs: [
        (pkgs.tesseract.override {
          enableLanguages = [
            "eng"
            "jpn"
          ];
        })
        pkgs.git
      ];
      # term-check: the CLI alone, or with the dependency parser that `--person` needs. The parser is a
      # separate package because it is large and its model is CC BY-SA 4.0.
      termCheck =
        pkgs:
        {
          pname,
          extraDependencies ? [ ],
        }:
        pkgs.python3Packages.buildPythonApplication {
          inherit pname;
          version = "0.1.0";
          pyproject = true;
          src = ./plugins/term-check/cli;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = [
            pkgs.python3Packages.sudachipy
            pkgs.python3Packages.sudachidict-core
          ]
          ++ extraDependencies;
          checkPhase = ''
            runHook preCheck
            python -m unittest discover -s tests -v
            runHook postCheck
          '';
          meta.mainProgram = "term-check";
        };
    in
    {
      packages = forAllSystems (pkgs: rec {
        shot-annotate = pkgs.python3Packages.buildPythonApplication {
          pname = "shot-annotate";
          version = "0.2.1";
          pyproject = true;
          src = ./plugins/shot-annotate/cli;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = with pkgs.python3Packages; [
            numpy
            pillow
          ];
          makeWrapperArgs = [
            "--prefix"
            "PATH"
            ":"
            (pkgs.lib.makeBinPath (runtimeTools pkgs))
          ];
          nativeCheckInputs = runtimeTools pkgs;
          checkPhase = ''
            runHook preCheck
            python -m unittest discover -s tests -v
            runHook postCheck
          '';
          meta.mainProgram = "shot-annotate";
        };
        term-check = termCheck pkgs { pname = "term-check"; };
        term-check-person = termCheck pkgs {
          pname = "term-check-person";
          extraDependencies = [
            pkgs.python3Packages.spacy
            pkgs.python3Packages.spacy-models.ja_core_news_sm
          ];
        };
        default = shot-annotate;
      });

      checks = forAllSystems (
        pkgs:
        {
          inherit (self.packages.${pkgs.stdenv.hostPlatform.system})
            shot-annotate
            term-check
            term-check-person
            ;
        }
        # Linux only: on macOS the checks look at the tools that come with the OS, which are run by hand.
        // pkgs.lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
          os-differences =
            pkgs.runCommand "os-differences-check"
              {
                nativeBuildInputs = [
                  pkgs.git
                  pkgs.perl
                  pkgs.procps
                  pkgs.util-linux
                ];
              }
              ''
                bash ${./plugins/os-differences}/check.sh | tee log
                # Every tool is supplied above, so a skipped check is a mistake here.
                if grep -q "^見ていない: " log; then exit 1; fi
                touch $out
              '';
        }
      );

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.shot-annotate}/bin/shot-annotate";
          meta.description = "Mark the changed regions of before/after screenshots";
        };
        shot-annotate = self.apps.${pkgs.stdenv.hostPlatform.system}.default;
        term-check = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.term-check}/bin/term-check";
          meta.description = "Find words you decided not to use in Japanese text";
        };
        term-check-person = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.term-check-person}/bin/term-check";
          meta.description = "term-check with the dependency parser that --person needs";
        };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [
              ps.numpy
              ps.pillow
              ps.sudachipy
              ps.sudachidict-core
            ]))
          ]
          ++ runtimeTools pkgs;
          shellHook = ''
            root="$(git rev-parse --show-toplevel 2>/dev/null || echo "$PWD")"
            export PYTHONPATH="$root/plugins/shot-annotate/cli/src:$root/plugins/term-check/cli/src''${PYTHONPATH:+:$PYTHONPATH}"
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
