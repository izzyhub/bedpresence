# bedpresence

ESP32-S3 bed-presence sensor PCB, designed in [atopile](https://atopile.io)
(`elec/src/bedpresence.ato`) and laid out in KiCad (`elec/layout/default`).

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

nix run .#build      # ato build (needs network + atopile sign-in, see below)
nix run .#drc        # KiCad DRC on the committed layout -> build/drc.json
nix run .#zener-build  # build the Zener port in zener/ (offline, no account)
nix flake check      # offline checks (below)
```

`nix flake check` runs, sandboxed and offline:

| check           | what                                                                      |
| --------------- | ------------------------------------------------------------------------- |
| `drc`           | Board and manufacturing checks with four documented USB1 exceptions |
| `layout-tools`  | `elec/tools/*.py` compile and `layout_check.py` / `render_board.py` run   |
| `atopile-smoke` | the packaged `ato` starts                                                 |
| `formatting`    | `nixfmt --check flake.nix`                                                |
| `zener`         | the Zener port (`zener/`) builds, its layout is in sync, netlist matches  |

The flake builds atopile from nixpkgs with `ATOPILE_ZIG_CPU=baseline`. The
cache.nixos.org binary has its Zig extensions compiled for the builder's CPU
(AVX-512) and crashes with `SIGILL` on CPUs without it.

### atopile sign-in

atopile 0.15 is the last CLI release and is in maintenance mode. Its package
registry is offline, so `atopile/mounting-holes` is vendored at
`elec/src/atopile/mounting-holes`. Part picking still works, but it needs a
sign-in:

```sh
nix develop -c ato auth login
```

For CI, store a session as the `ATOPILE_SESSION` secret (GitHub and Gitea).
Without that secret, the `build` job is skipped with a warning. To get the
session JSON, log in with the file backend:

```sh
PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring nix develop -c ato auth login
cat ~/.config/atopile/clerk_oauth_session.json
```

## CI

`.github/workflows/ci.yml` and `.gitea/workflows/ci.yml` do the same work:

- **check**: `nix flake check`, plus the DRC report uploaded as an artifact
- **build**: `ato build --frozen` (fails if the PCB would change), with
  `build/` uploaded as an artifact

Gitea ignores `.github/workflows` once `.gitea/workflows` exists. The Gitea
workflow uses the runner's Nix if it has one, and otherwise installs Nix and
caches the store with actions/cache.

## MCP servers

`.mcp.json` starts `kicad-mcp-pro` through `nix run .#kicad-mcp-pro`. It is
launched with uv at a pinned version, and the flake wires in Nix's `kicad-cli`.

atopile no longer ships an MCP server: `ato mcp` was removed after 0.14.0.
