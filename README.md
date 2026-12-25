# bedpresence

ESP32-S3 bed-presence sensor PCB, designed in
[Zener](https://github.com/diodeinc/pcb) (`zener/Bedpresence.zen`) and laid out
in **KiCad 10** (`zener/layout/Bedpresence`). Older KiCad versions cannot open
the board.

After changing a `.zen` file or `elec/catalog/parts.json`, or after saving the
board in KiCad, run `nix run .#zener-build` and commit the result: the `zener`
check fails if the committed layout differs from what the source generates.

The earlier [atopile](https://atopile.io) design (`elec/src`,
`elec/layout/default`) is kept for reference and is no longer developed. Its
layout is unfinished and CI does not check it.

## Board verification

Run `nix build .#checks.x86_64-linux.zener` on x86_64 Linux to generate
the checked board and manufacturing files in `result/review/`.
See the [verification guide](elec/catalog/README.md) for the parts catalog,
output checks and known USB1 clearance exceptions.

## Nix

The flake provides atopile 0.15, KiCad 10 (`kicad-small`, without the 3D model
library) and the kicad-mcp-pro MCP server. It supports `x86_64-linux` and
`aarch64-linux`.

```sh
nix develop          # shell with ato, kicad, kicad-cli, kicad-mcp-pro, uv
# or, with direnv:
direnv allow

nix run .#build      # ato build (offline; updates the PCB from the .ato source)
nix run .#drc        # KiCad DRC on the Zener board -> build/drc.json
nix run .#zener-build  # build the board in zener/ (offline, no account)
nix flake check      # offline checks (below)
```

`nix flake check` runs, sandboxed and offline:

| check           | what                                                                      |
| --------------- | ------------------------------------------------------------------------- |
| `layout-tools`  | `elec/tools/*.py` compile and `layout_check.py` / `render_board.py` run   |
| `atopile-smoke` | the packaged `ato` starts                                                 |
| `formatting`    | `nixfmt --check flake.nix`                                                |
| `zener`         | the board builds, its layout is in sync, and it passes the circuit, DRC (four documented USB1 exceptions) and manufacturing checks |

The flake builds atopile from nixpkgs with `ATOPILE_ZIG_CPU=baseline`. The
cache.nixos.org binary has its Zig extensions compiled for the builder's CPU
(AVX-512) and crashes with `SIGILL` on CPUs without it.

### atopile's cloud services

atopile 0.15 is the last CLI release and is in maintenance mode, and this repo
no longer depends on any of its online services:

- **Packages**: the registry is offline, so `atopile/mounting-holes` is
  vendored at `elec/src/atopile/mounting-holes` like the other dependencies.
- **Part picking** now needs an atopile sign-in, so every resistor and
  capacitor is pinned to the part the picker originally chose. The footprint,
  symbol and model live in `elec/src/parts/<MPN>/`, and the retypes are at the
  bottom of `elec/src/bedpresence.ato`. atopile does **not** check a pinned
  part's value against the design's constraint (and the BOM's Value column
  shows the constraint), so if you change a value, change the pinned part too.
- **Layout overrides** made in KiCad get reset by atopile on rebuild if they
  live on a pad. The solid zone connection on USB1's ground pads is therefore
  set in the library footprint
  (`elec/src/parts/Shenzhen_Kinghelm_Elec_KH_TYPE_C_16P`).

To pick a *new* part with atopile you'd need `ato auth login`; otherwise add a
part directory by hand, as above.

## CI

`.gitea/workflows/ci.yml` runs on sophie's host Nix runners (`nix-build`):
`nix flake check`, then uploads the DRC report and the reviewed board and
manufacturing files as an artifact. `.github/workflows/ci.yml` does the same on a
GitHub `ubuntu-latest` runner, for a GitHub mirror. Gitea ignores
`.github/workflows` once `.gitea/workflows` exists.

## MCP servers

`.mcp.json` starts `kicad-mcp-pro` through `nix run .#kicad-mcp-pro`. It is
launched with uv at a pinned version, and the flake wires in Nix's `kicad-cli`.

atopile no longer ships an MCP server: `ato mcp` was removed after 0.14.0.
