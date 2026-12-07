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
    in
    {
      packages = forAllSystems (pkgs: rec {
        shot-annotate = pkgs.python3Packages.buildPythonApplication {
          pname = "shot-annotate";
          version = "0.1.0";
          pyproject = true;
          src = ./plugins/shot-annotate/cli;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = with pkgs.python3Packages; [
            numpy
            pillow
          ];
          checkPhase = ''
            runHook preCheck
            python -m unittest discover -s tests -v
            runHook postCheck
          '';
          meta.mainProgram = "shot-annotate";
        };
        default = shot-annotate;
      });

      checks = forAllSystems (pkgs: {
        shot-annotate = self.packages.${pkgs.stdenv.hostPlatform.system}.shot-annotate;
      });

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.shot-annotate}/bin/shot-annotate";
          meta.description = "Mark the changed regions of before/after screenshots";
        };
        shot-annotate = self.apps.${pkgs.stdenv.hostPlatform.system}.default;
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (ps: [
              ps.numpy
              ps.pillow
            ]))
          ];
          shellHook = ''
            export PYTHONPATH="$(git rev-parse --show-toplevel 2>/dev/null || echo "$PWD")/plugins/shot-annotate/cli/src''${PYTHONPATH:+:$PYTHONPATH}"
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt);
    };
}
