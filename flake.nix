{
  description = "bedpresence: ESP32-S3 bed-presence sensor PCB (atopile + KiCad)";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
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

          # circuit-synth port (circuit-synth/): Python -> KiCad 10 schematic.
          # circuit-synth and kicad-sch-api are built from pinned PyPI sdists.
          csPkgs = pkgs.callPackage ./circuit-synth/nix/packages.nix { };
          kicadSymbolDir = "${kicad.libraries.symbols}/share/kicad/symbols";
          # Same interpreter KiCad's pcbnew module is built for, so one env
          # can also run circuit-synth/tools/build_lib.py.
          circuit-synth-python = pkgs.python3.withPackages (_: [ csPkgs.circuit-synth ]);

          # `nix run .#circuit-synth [OUTDIR]`: generate the KiCad project.
          circuit-synth = pkgs.writeShellApplication {
            name = "bedpresence-circuit-synth";
            runtimeInputs = [
              circuit-synth-python
              kicad
            ];
            text = ''
              export KICAD10_SYMBOL_DIR="''${KICAD10_SYMBOL_DIR:-${kicadSymbolDir}}"
              exec python3 circuit-synth/bedpresence.py "$@"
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
            circuit-synth
            circuit-synth-python
            ;
          inherit (csPkgs) kicad-sch-api;
          circuit-synth-lib = csPkgs.circuit-synth;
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
          circuit-synth = app p.circuit-synth "Generate the circuit-synth port's KiCad project";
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

          # circuit-synth port: generate the schematic offline, export its
          # netlist with KiCad and compare it with the routed reference board
          # (fails on any connectivity/part difference). ERC is recorded in
          # $out but doesn't gate: circuit-synth's output has known violations
          # (see PORT_NOTES.md).
          circuit-synth =
            let
              csSrc = lib.fileset.toSource {
                root = ./.;
                fileset = lib.fileset.unions [
                  ./circuit-synth
                  ./elec/tools
                  ./elec/layout
                ];
              };
            in
            pkgs.runCommand "bedpresence-circuit-synth"
              {
                nativeBuildInputs = [
                  p.circuit-synth-python
                  p.kicad
                ];
              }
              ''
                export HOME=$TMPDIR PYTHONPYCACHEPREFIX=$TMPDIR/pycache
                export KICAD10_SYMBOL_DIR=${p.kicad.libraries.symbols}/share/kicad/symbols
                cp -r ${csSrc} src && chmod -R u+w src && cd src
                python3 circuit-synth/bedpresence.py circuit-synth/kicad > generate.log 2>&1 \
                  || { tail -50 generate.log; exit 1; }
                sch=circuit-synth/kicad/bedpresence/bedpresence.kicad_sch
                kicad-cli sch export netlist -o circuit-synth/kicad/bedpresence-kicad.net $sch
                mkdir -p $out
                kicad-cli sch erc --format json -o $out/erc.json $sch
                kicad-cli sch erc -o $out/erc.txt $sch | tee $out/erc-summary.txt
                cp -r circuit-synth/kicad circuit-synth/lib $out/
                python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb \
                  circuit-synth/kicad/bedpresence-kicad.net > $out/compare.txt \
                  || { cat $out/compare.txt; exit 1; }
                cat $out/compare.txt
                # circuit-synth's own netlist: recorded, not gating (it lists
                # the schematic's PWR_FLAGs as parts; see PORT_NOTES.md)
                python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb \
                  circuit-synth/kicad/bedpresence/bedpresence.net > $out/compare-circuit-synth.txt || true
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
            ];
          };

          # circuit-synth port: `python3 circuit-synth/bedpresence.py`.
          circuit-synth = pkgs.mkShell {
            packages = [
              p.circuit-synth-python
              p.kicad
              pkgs.git
              pkgs.nixfmt
            ];
            env = {
              KICAD10_SYMBOL_DIR = "${p.kicad.libraries.symbols}/share/kicad/symbols";
              # pcbnew, for circuit-synth/tools/build_lib.py
              PYTHONPATH = "${p.kicad.base}/${pkgs.python3.sitePackages}";
            };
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
