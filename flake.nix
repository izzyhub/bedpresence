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

      # tscircuit port (tscircuit/): hash of the fixed-output `bun install`.
      # bun only installs the host platform's optional native packages, so
      # the hash is per system. To update: set it to lib.fakeHash and copy the
      # hash from the error of `nix build .#tscircuit-node-modules`.
      tscircuitDepsHash = {
        x86_64-linux = "sha256-870qG63oqnH8y7p1DEYqpvYYIHaypeWazwDiv2i7Ris=";
        aarch64-linux = "sha256-4GrFCxL5b066yQ5D1/YMZB8BPmV9B7iIHxwpP8jAi9s=";
      };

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

          # tscircuit's npm dependencies, fetched once by bun from tscircuit/bun.lock
          # as a fixed-output derivation (network allowed, output pinned by hash).
          # No patching (a FOD can't refer to the store); the CLI runs under bun.
          tscircuit-node-modules = pkgs.stdenvNoCC.mkDerivation {
            pname = "bedpresence-tscircuit-node-modules";
            version = "0.1.0";
            src = lib.fileset.toSource {
              root = ./tscircuit;
              fileset = lib.fileset.unions [
                ./tscircuit/package.json
                ./tscircuit/bun.lock
              ];
            };
            nativeBuildInputs = [
              pkgs.bun
              pkgs.cacert
            ];
            dontConfigure = true;
            buildPhase = ''
              export HOME=$TMPDIR
              bun install --frozen-lockfile --ignore-scripts --no-progress
            '';
            installPhase = ''
              rm -rf node_modules/.cache
              mkdir -p $out
              cp -r node_modules $out/
            '';
            dontFixup = true;
            outputHashMode = "recursive";
            outputHashAlgo = "sha256";
            outputHash = tscircuitDepsHash.${pkgs.stdenv.hostPlatform.system};
          };
        in
        {
          inherit
            atopile
            kicad
            kicad-mcp-pro
            build
            drc
            tscircuit-node-modules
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
          tsSrc = lib.fileset.toSource {
            root = ./.;
            fileset = lib.fileset.unions [
              ./elec/layout
              ./elec/tools
              ./elec/catalog
              ./tscircuit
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

          # tscircuit port: build it offline and check its netlist against the
          # KiCad reference board (same parts, designators and connectivity).
          tscircuit-netlist =
            pkgs.runCommand "bedpresence-tscircuit-netlist"
              {
                nativeBuildInputs = [
                  pkgs.bun
                  pkgs.python3
                ];
              }
              ''
                export HOME=$TMPDIR PYTHONPYCACHEPREFIX=$TMPDIR/pycache
                cp -r ${tsSrc} work && chmod -R u+w work && cd work
                ln -s ${p.tscircuit-node-modules}/node_modules tscircuit/node_modules
                (cd tscircuit && bun node_modules/tscircuit/cli.mjs build index.circuit.tsx \
                  --disable-parts-engine --routing-disabled --kicad-project --ignore-warnings)
                mkdir -p $out
                python3 tscircuit/scripts/finish.py tscircuit/dist/index/kicad/index.kicad_pcb $out/unrouted.kicad_pcb
                python3 elec/tools/netlist.py json $out/unrouted.kicad_pcb > $out/netlist.json
                python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb $out/netlist.json \
                  > $out/compare.txt || { cat $out/compare.txt; exit 1; }
                cat $out/compare.txt
              '';

          # tscircuit port, autorouted on the reference placement, then KiCad DRC.
          # Fails on unrouted connections or on any DRC error except the USB-C
          # footprint's NPTH hole clearance (also present on the reference board).
          tscircuit-layout =
            pkgs.runCommand "bedpresence-tscircuit-layout"
              {
                nativeBuildInputs = [
                  pkgs.bun
                  pkgs.python3
                  p.kicad
                ];
              }
              ''
                export HOME=$TMPDIR
                cp -r ${tsSrc} work && chmod -R u+w work && cd work
                ln -s ${p.tscircuit-node-modules}/node_modules tscircuit/node_modules
                (cd tscircuit && bun node_modules/tscircuit/cli.mjs build index.circuit.tsx \
                  --disable-parts-engine --kicad-project --ignore-warnings)
                mkdir -p $out
                python3 tscircuit/scripts/finish.py tscircuit/dist/index/kicad/index.kicad_pcb routed.kicad_pcb
                python3 elec/tools/verify.py routed.kicad_pcb $out/review
                mkdir -p $out/kicad
                cp tscircuit/dist/index/kicad/index.kicad_sch $out/kicad/
                cp $out/review/board.kicad_pcb $out/kicad/index.kicad_pcb
                cp $out/review/board.kicad_pro $out/kicad/index.kicad_pro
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
              # tscircuit port: `cd tscircuit && bun install && bunx tsci ...`
              pkgs.bun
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
