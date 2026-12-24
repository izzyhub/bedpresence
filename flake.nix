{
  description = "bedpresence: ESP32-S3 bed-presence sensor PCB (atopile + KiCad)";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    # Zener's compiler pins Rust 1.100; nixpkgs is still on 1.99.
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      rust-overlay,
    }:
    let
      inherit (nixpkgs) lib;
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];
      forAllSystems = f: lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});

      # kicad-mcp-pro isn't in nixpkgs; it's launched with uv at this version.
      # (atopile has no MCP server any more: `ato mcp` was removed after 0.14.0.)
      kicadMcpProVersion = "4.37.0";

      mkPackages =
        pkgs:
        let
          py = pkgs.python3Packages;

          # nixpkgs' atopile compiles its Zig extensions for the *build host's*
          # CPU (upstream defaults to -Dcpu=native), so the cache.nixos.org
          # binary uses AVX-512 and dies with SIGILL on CPUs without it.
          # Upstream's CMake reads ATOPILE_ZIG_CPU; build portably instead.
          atopile = py.toPythonApplication (
            py.atopile.overridePythonAttrs (old: {
              env = (old.env or { }) // {
                ATOPILE_ZIG_CPU = "baseline";
              };
              # Upstream's test suite is slow and already ran on this source in
              # nixpkgs; pythonImportsCheck still loads the Zig extensions.
              doCheck = false;
            })
          );

          kicad = pkgs.kicad-small;

          # PyPI wheels (grpcio, ...) expect a FHS libstdc++; NixOS has none.
          uvRuntimeLibs = lib.makeLibraryPath [
            pkgs.stdenv.cc.cc.lib
            pkgs.zlib
          ];

          kicad-mcp-pro = pkgs.writeShellApplication {
            name = "kicad-mcp-pro";
            runtimeInputs = [
              pkgs.uv
              kicad
            ];
            text = ''
              export LD_LIBRARY_PATH="${uvRuntimeLibs}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
              export KICAD_MCP_KICAD_CLI="''${KICAD_MCP_KICAD_CLI:-${kicad}/bin/kicad-cli}"
              export UV_PYTHON_DOWNLOADS=never
              exec uv tool run --python ${pkgs.python313}/bin/python3 \
                --from kicad-mcp-pro==${kicadMcpProVersion} kicad-mcp-pro "$@"
            '';
          };

          # Zener (diodeinc/pcb) compiler, for the port in zener/.
          rust = (rust-overlay.lib.mkRustBin { } pkgs).stable."1.100.0".minimal;
          zener = pkgs.callPackage ./nix/pcbc.nix {
            inherit kicad;
            rustPlatform = pkgs.makeRustPlatform {
              cargo = rust;
              rustc = rust;
            };
          };

          # `nix run .#zener-build`: build the Zener port and regenerate its
          # KiCad layout (offline; no Diode account needed). Regenerates
          # zener/catalog.zen from elec/catalog/parts.json first.
          zener-build = pkgs.writeShellApplication {
            name = "bedpresence-zener-build";
            runtimeInputs = [
              zener
              pkgs.python3
            ];
            text = ''
              python3 elec/tools/sync_catalog.py
              cd zener
              pcb build Bedpresence.zen
              exec pcb layout --no-open Bedpresence.zen "$@"
            '';
          };

          # `nix run .#build`: full atopile build (needs network for the part
          # picker and package registry, so it can't be a sandboxed check).
          build = pkgs.writeShellApplication {
            name = "bedpresence-build";
            runtimeInputs = [
              atopile
              kicad
              pkgs.git
            ];
            text = ''
              exec ato build "$@"
            '';
          };

          # `nix run .#drc`: KiCad DRC on the committed layout.
          drc = pkgs.writeShellApplication {
            name = "bedpresence-drc";
            runtimeInputs = [ kicad ];
            text = ''
              pcb="''${1:-elec/layout/default/default.kicad_pcb}"
              out="''${2:-build/drc.json}"
              mkdir -p "$(dirname "$out")"
              exec kicad-cli pcb drc --refill-zones --severity-error --exit-code-violations \
                --format json --output "$out" "$pcb"
            '';
          };
        in
        {
          inherit
            atopile
            kicad
            kicad-mcp-pro
            build
            drc
            zener
            zener-build
            ;
        };
    in
    {
      packages = forAllSystems (
        pkgs:
        let
          p = mkPackages pkgs;
        in
        p // { default = p.build; }
      );

      apps = forAllSystems (
        pkgs:
        let
          p = self.packages.${pkgs.stdenv.hostPlatform.system};
          app = drv: desc: {
            type = "app";
            program = lib.getExe drv;
            meta.description = desc;
          };
        in
        {
          default = app p.build "Build the board with atopile";
          build = app p.build "Build the board with atopile";
          drc = app p.drc "Run KiCad DRC on the committed layout";
          ato = app p.atopile "atopile CLI";
          kicad-mcp-pro = app p.kicad-mcp-pro "KiCad MCP Pro server (stdio)";
          pcb = app p.zener "Zener compiler (pcbc)";
          zener-build = app p.zener-build "Build the Zener port and its KiCad layout";
        }
      );

      # Sandboxed (offline) checks: `nix flake check`.
      checks = forAllSystems (
        pkgs:
        let
          p = self.packages.${pkgs.stdenv.hostPlatform.system};
          src = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./elec/layout
              ./elec/tools
              ./elec/catalog
              ./ato.yaml
            ];
          };
          # Everything `ato build` reads.
          atoSrc = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./elec/src
              ./elec/layout
              ./ato.yaml
            ];
          };
          zenerSrc = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./elec/layout
              ./elec/tools
              ./elec/catalog
              ./zener
            ];
          };
        in
        {
          # The compiler imports and runs (catches the SIGILL problem above).
          atopile-smoke = pkgs.runCommand "atopile-smoke" { nativeBuildInputs = [ p.atopile ]; } ''
            export HOME=$TMPDIR
            ato --version
            touch $out
          '';

          # Full atopile build, offline: the dependencies are vendored and every
          # passive is pinned (elec/src/parts), so the part picker is never
          # called. --frozen fails if the committed PCB is out of date with the
          # .ato source. The BOM and generated outputs land in $out.
          ato-build =
            pkgs.runCommand "bedpresence-ato-build"
              {
                nativeBuildInputs = [
                  p.atopile
                  p.kicad
                  pkgs.git
                ];
              }
              ''
                export HOME=$TMPDIR XDG_CONFIG_HOME=$TMPDIR/config
                export PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring
                cp -r ${atoSrc} work
                chmod -R u+w work
                cd work
                ato build --frozen
                mkdir -p $out
                cp -r build/builds/default/. $out/
              '';

          # The raw drc app stays strict. CI accepts only the documented USB1 gaps.
          drc =
            pkgs.runCommand "bedpresence-drc"
              {
                nativeBuildInputs = [
                  p.kicad
                  pkgs.python3
                ];
              }
              ''
                export HOME=$TMPDIR PYTHONPYCACHEPREFIX=$TMPDIR/pycache
                cd ${src}
                python3 elec/tools/test_verification.py
                python3 elec/tools/verify.py elec/layout/default/default.kicad_pcb "$out"
              '';

          # The repo's layout helper scripts still parse the board.
          layout-tools =
            pkgs.runCommand "bedpresence-layout-tools" { nativeBuildInputs = [ pkgs.python3 ]; }
              ''
                export PYTHONPYCACHEPREFIX=$TMPDIR/pycache # source is read-only
                cd ${src}
                python3 -m py_compile elec/tools/*.py
                mkdir -p $out
                python3 elec/tools/layout_check.py elec/layout/default/default.kicad_pcb > $out/layout_check.txt
                python3 elec/tools/render_board.py $out/board.svg
                cat $out/layout_check.txt
              '';

          # The Zener port builds offline, its committed layout is in sync with
          # the source, and it is connected exactly like the atopile board.
          zener =
            pkgs.runCommand "bedpresence-zener"
              {
                nativeBuildInputs = [
                  p.zener
                  p.kicad
                  pkgs.python3
                ];
              }
              ''
                export HOME=$TMPDIR
                cp -r ${zenerSrc} src
                chmod -R u+w src
                cd src
                python3 elec/tools/sync_catalog.py --check
                cd zener
                board=layout/Bedpresence/Bedpresence.kicad_pcb
                cp $board $TMPDIR/committed.kicad_pcb
                pcb build --offline Bedpresence.zen
                pcb layout --offline --no-open Bedpresence.zen
                cmp $board $TMPDIR/committed.kicad_pcb \
                  || { echo "zener/$board is out of sync: run nix run .#zener-build"; exit 1; }
                mkdir -p $out
                cd ..
                python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb \
                  zener/$board > $out/compare.txt \
                  || { cat $out/compare.txt; exit 1; }
                tail -3 $out/compare.txt
                python3 elec/tools/verify.py zener/$board $out/review
                cp $out/review/drc.json $out/drc.json
              '';

          formatting = pkgs.runCommand "nixfmt-check" { nativeBuildInputs = [ pkgs.nixfmt ]; } ''
            nixfmt --check ${./flake.nix}
            touch $out
          '';
        }
      );

      devShells = forAllSystems (
        pkgs:
        let
          p = self.packages.${pkgs.stdenv.hostPlatform.system};
        in
        {
          # Everything, including the MCP servers and KiCad GUI.
          default = pkgs.mkShell {
            packages = [
              p.atopile
              p.kicad
              p.kicad-mcp-pro
              p.drc
              pkgs.uv
              pkgs.python3
              pkgs.git
              pkgs.nixfmt
              p.zener
            ];
          };

          # Lean shell for CI.
          ci = pkgs.mkShell {
            packages = [
              p.atopile
              p.kicad
              pkgs.git
            ];
          };
        }
      );

      formatter = forAllSystems (pkgs: pkgs.nixfmt-tree);
    };
}
