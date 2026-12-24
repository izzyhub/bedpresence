# tscircuit port: notes

## Current verified workflow

Run `nix build .#checks.x86_64-linux.tscircuit-layout` from the repository
root. Open `result/review/board.kicad_pcb` with its matching project.
See [verification](elec/catalog/README.md) for the full output list.

`tscircuit/index.circuit.tsx` uses 0.20 mm tracks and pad gaps, 0.25 mm
hole clearance and 0.50 mm board edge and pour margins. With 0.60/0.30 mm
vias, set the minimum drill-to-drill gap to 0.50 mm to leave 0.20 mm
between annuli. Recalculate this for other via sizes. These settings are
a starting point for similar two-layer boards. The rails still use signal
widths and the USB pair needs engineering review.

The raw export needs three corrections in `tscircuit/scripts/finish.py`.
The routing bridge on U7 gets an unwanted solder mask opening, U5 gets
paste despite being a bare programming contact, and only F.Cu receives
the antenna keepout. After correcting these, KiCad refills the ground planes
and checks both connectivity and manufacturing layers. The routed board
matches all 30 multi-pin nets. Only the four original USB1 errors remain
under the reference rules.

To review an existing raw export in a fresh output directory, from the root:

```sh
python3 tscircuit/scripts/finish.py tscircuit/dist/index/kicad/index.kicad_pcb /tmp/routed.kicad_pcb
python3 elec/tools/verify.py /tmp/routed.kicad_pcb build/review-01
```

---

## Original evaluation archive

The following notes describe the initial port before these changes. Use
the workflow above for current commands, measurements and limitations.

This branch ports the bedpresence board from atopile to
[tscircuit](https://github.com/tscircuit/tscircuit) (React/TypeScript, CLI `tsci`).
The port is in `tscircuit/`. The atopile sources (`elec/src`, `ato.yaml`) and the
KiCad reference layout (`elec/layout/default`) are still here, so you can compare
the two.

Versions: `tscircuit` 0.0.3388 (`@tscircuit/cli` 0.1.2516, core 0.0.2559), bun 1.4.5,
KiCad 10.0.9. All of them are pinned by `tscircuit/bun.lock` and `flake.lock`.

## What was ported, and how

```
tscircuit/
  index.circuit.tsx        board: reference placement, autorouted, GND pours, antenna keepout
  autoplace.circuit.tsx    the same circuit with tscircuit's automatic placement (doesn't work, see below)
  lib/parts.tsx            atomic parts: footprint + LCSC part + pin names
  lib/modules.tsx          UsbC, Ldo3v3, Esp32S3 (decoupling + EN circuit), FsrChannel
  lib/bedpresence.tsx      top level: nets, SPI bus, a 4-row channel table, JTAG, mounting holes
  lib/placement.tsx        React context: designator -> pcbX/pcbY/pcbRotation
  reference-placement.json positions taken from the hand-placed KiCad board
  footprints/*.kicad_mod   the atopile design's KiCad footprints, re-saved by KiCad
  scripts/                 import-footprints.sh, extract-placement.py, netlist-json.py
```

- **Same parts.** Every part has the reference board's LCSC number, set with
  `supplierPartNumbers={{ jlcpcb: [...] }}`. atopile chose the passives from
  constraints. Here they're fixed to the parts its picker chose; for example
  the 3.9k ±5% limit resistor became C43251, a 4.02k 1% part.
- **Same footprints.** Every part uses the `.kicad_mod` that atopile used,
  imported straight into TSX (`import fp from "../footprints/X.kicad_mod"`,
  then `footprint={fp}`). The passive footprints come from atopile's picker
  output (`elec/src/parts/{UNI_ROYAL,Samsung}_*`, which is gitignored).
- **Same designators.** Each module takes its designators as props, so the
  board keeps R1..R11, C1..C14, U1..U7, USB1, SW1, P1..P4 and H1..H4.
- **Structure.** `FsrChannel` is one component, used 4 times from a table of
  `{cs, adc, pot, limit, filter, ...}`. Parts are wired with
  `connections={{ VDD: "net.V3V3", nCS: "U7.IO11" }}` instead of `<trace>`
  spaghetti. The atopile design comments (wiper current limit, ADC1 vs ADC2,
  the RC filter) are kept in the modules' doc comments.

### How it reads

Here is one channel, compared with the atopile top level, which repeats the
block 4 times inline:

```tsx
<Mcp41010 name={refs.pot} connections={{
  VDD: power.vcc, VSS: power.gnd, SCK: p.spi.sck, SI: p.spi.mosi, nCS: p.cs, PW0: sense }} />
<Decoupling name={refs.potCap} capacitance="100nF" pos={power.vcc} neg={power.gnd} />
<Resistor name={refs.limit} resistance="4.02k" connections={{ pin1: power.vcc, pin2: `${refs.pot}.PA0` }} />
<ScrewTerminal2 name={refs.conn} connections={{ pin1: sense, pin2: power.gnd }} />
```

```tsx
{channels.map(({ cs, adc, ...refs }) => (
  <FsrChannel key={refs.pot} refs={refs} power={power3v3} spi={spi} cs={io(cs)} adc={io(adc)} />
))}
```

It's plain TypeScript, so you get loops, functions, types, `tsc --noEmit`, LSP
completion on element props, and Claude Code knows it well. The tradeoffs:

- **Connections are strings.** `"U7.IO11"` and `"net.V3V3"` are selectors.
  `tsc` doesn't check them. A typo is caught only at build time, as
  "Could not find port for selector".
- **No interface types.** atopile's `ElectricPower` and `SPIBus` interfaces
  became plain `{vcc, gnd}` objects.
- **No parameter solving.** There are no constraints like `10kohm +/- 5%` and no
  picking a part from them. You pin parts yourself, or use tscircuit's cloud
  parts engine (see below).

### Lines of code

These counts leave out blank lines and comments.

| | atopile | tscircuit |
|---|---|---|
| project's own design files | 140 (`bedpresence.ato` + `MCP41010…ato`) | 274 (`index.circuit.tsx` + `lib/*.tsx`) |
| including the vendored modules/parts it uses | ~390 (esp32-s3, ams1117, usb-connectors, TC2050, buttons, vregs, 6 part .ato files; mounting-holes lib excluded) | 274 (everything; part definitions are in `lib/parts.tsx`) |

The tscircuit version is self-contained. In atopile, the per-part pin maps and
the ESP32 module live in vendored packages.

## Compare result

Run `netlist.py compare` against the KiCad reference board (it compares
connectivity and LCSC numbers):

```
$ python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb dist/netlist.json
nets: 30 in reference, 30 in candidate, 30 identical

MATCH
```

`dist/netlist.json` is `scripts/netlist-json.py` run on tscircuit's exported
`.kicad_pcb`. You can also pass the `.kicad_pcb` straight to `netlist.py`, which
also gives MATCH. The JSON step exists only because tscircuit writes the
part number as `Supplier Part Number` rather than `LCSC`. With the JSON, the
LCSC numbers are compared too, and they all match.

The result is the same on the unrouted export and on the autorouted one.

## Layout

### Reusing the hand layout

- **Placement can be reused.** `scripts/extract-placement.py` reads the
  position, rotation and side of every footprint from the KiCad board.
  `index.circuit.tsx` applies them through a React context, so the circuit
  code has no coordinates in it.
- **Routing can't be reused.** tscircuit has no KiCad-board import for traces.
  The 375 segments and 75 vias would have to be turned into `<trace pcbPath>`
  or `pcbTracePaths` JSON by hand. In the other direction, tscircuit exports a
  fresh `.kicad_pcb`. There is no "update PCB from netlist" that keeps your
  KiCad routing.
- **What that means for you:** you'd either lay out in tscircuit, or treat
  tscircuit as a netlist and BOM source and keep doing layout in KiCad. The
  second option needs a netlist handoff (`tsci export -f kicad_sch`, then
  KiCad's "update PCB from schematic"). I didn't test that handoff.

### Autorouter on the reference placement

`<board routeRemaining>` routes every connection in about 13 s on this machine.
The router is local (`@tscircuit/capacity-autorouter`), and the sandboxed Nix
check runs it with no network. The routed board exported to KiCad:

- 641 segments and 80 vias. The hand layout has 375 segments and 75 vias.
- `kicad-cli pcb drc --refill-zones`:
  - **0 unconnected items.**
  - **2 errors**, both USB-C footprint NPTH hole-clearance errors (B1/B12). The
    reference board has the same kind of error, 4 of them.
  - 94 warnings: footprint-library, silkscreen-overlap and silk-over-copper
    warnings, which are cosmetic.
- With the default vias (0.3 mm pad, 0.2 mm drill), KiCad's default 0.25 mm
  hole clearance failed with 29 track-to-via errors. Setting
  `pcbStyle={{ viaPadDiameter: 0.6, viaHoleDiameter: 0.3 }}` fixed that, and
  it's a JLC-friendly via anyway.
- **Quality: valid but not good.** Lots of long diagonal runs at odd angles.
  Every trace is the default width, so the 5 V and 3V3 rails are as thin as
  the signals; I didn't try per-net widths. Signals run under the ESP32
  module. I'd use it for a prototype; I wouldn't send it to fab without
  cleanup in KiCad.
- Without `routeRemaining`, the default "preflight" policy skips routing as
  soon as there are more than 50 connections. The build then reports 124
  errors, which is a confusing first experience.

### Automatic placement (`autoplace.circuit.tsx`)

Automatic placement didn't work on this board:

- Footprints overlap (the TC2050 lands on the ESP32, and the terminal blocks
  overlap each other).
- Two capacitors sit off the board, and the mounting holes land in the middle
  of the board.
- The 2 placement errors then make the build skip autorouting entirely.

Getting a usable result would take `<group>` layouts or hand coordinates. I
didn't try that.

### Schematic

tscircuit also generates a schematic (`--schematic-png`, `kicad_sch`). It came
out as one messy sheet with crossing wires. USB1's symbol shows only its shield
pins, which looks like
[tscircuit#3085](https://github.com/tscircuit/tscircuit/issues/3085) (USB-C
style pin names). Making it readable would take `schX`/`schY`,
`<schematicsheet>` and `<schematicsection>` work. I didn't do that.

## How to build

```sh
nix develop                       # bun is in the default shell now
cd tscircuit
bun install                       # network; pinned by bun.lock
bunx tsci build index.circuit.tsx --disable-parts-engine --kicad-project --pcb-png
#   -> dist/index/{circuit.json,pcb.png,kicad/index.kicad_pcb}
bunx tsci build index.circuit.tsx --disable-parts-engine --routing-disabled --kicad-project  # fast, unrouted
python3 scripts/netlist-json.py dist/index/kicad/index.kicad_pcb > dist/netlist.json
python3 ../elec/tools/netlist.py compare ../elec/layout/default/default.kicad_pcb dist/netlist.json
bunx tsci dev                     # local browser preview (not tried here)
```

Nix, sandboxed and offline:

```sh
nix build .#checks.x86_64-linux.tscircuit-netlist   # build + netlist compare (MATCH)
nix build .#checks.x86_64-linux.tscircuit-layout    # autoroute + KiCad DRC; result/kicad is the routed KiCad project
nix flake check                                     # runs both, plus the existing checks
```

To re-import footprints after changing a part:
`nix develop -c tscircuit/scripts/import-footprints.sh`. It needs atopile's
picked passives in `elec/src/parts`, or set `PICKED=<path>`. To re-extract
placement after moving parts in KiCad:
`python3 tscircuit/scripts/extract-placement.py > tscircuit/reference-placement.json`.

### Nix packaging

- **How the dependencies are fetched.** `packages.<system>.tscircuit-node-modules`
  is a fixed-output derivation. It runs `bun install --frozen-lockfile
  --ignore-scripts` on `tscircuit/bun.lock` and has a per-system hash
  (`tscircuitDepsHash` in `flake.nix`). bun installs only the host platform's
  optional native packages, so x86_64 and aarch64 have different hashes. Both
  hashes are filled in. `--rebuild` reproduced the x86_64 hash, and the
  aarch64 one built (and its `tscircuit-netlist` check passed) under binfmt
  emulation.
- **Tradeoffs:**
  - The output is **838 MB**: tscircuit pulls in ~240 packages, including
    ngspice, manifold, resvg and rollup.
  - The output is one opaque blob, so it can't share store paths per package.
  - Any `bun.lock` change means a hash bump on both systems: set the hash to
    `lib.fakeHash`, build, and copy the hash from the error.
  - `bun2nix` (one fetchurl per package, cacheable, no per-system hash) would
    be nicer. It isn't in nixpkgs and would be a new flake input, so I didn't
    use it.
- **NixOS compatibility.** The CLI is `#!/usr/bin/env bun` JavaScript and runs
  under nixpkgs' bun. The only prebuilt native modules are
  `@resvg/resvg-js-*` (PNG rendering) and `@rollup/rollup-*` (`.node` N-API
  libraries, loaded into bun's process). They work on this NixOS host without
  nix-ld. The checks don't render PNGs. Nothing downloads a standalone binary.
  The footprint loader, the kicad_mod parser and the autorouter are pure JS or
  WASM.
- **Other flake changes:**
  - `bun` is added to the default devShell.
  - `nixfmt --check` passes.
  - `nix flake check` still fails only on the existing `drc` check (the 4
    known USB-C errors).

## Friction, bugs and workarounds

1. **tscircuit can't parse atopile-written footprints.** Every `.kicad_mod`
   from atopile's writer (`faebryk_convert`) fails with
   `Class "locked" not registered for parent "fp_circle"`. Once the
   `(locked no)` lines are stripped, it fails again with
   `fp_line encountered unsupported child token "layers"`, because atopile
   writes both `(layer)` and `(layers)`. That part is arguably atopile's fault;
   KiCad tolerates it. *Workaround:* round-trip the files through
   `kicad-cli fp upgrade` (`scripts/import-footprints.sh`). KiCad refused to
   load the mounting-hole file as a library ("Unable to load library"),
   probably because of the `:` in its footprint name. tscircuit reads that file
   as-is, so it's copied unchanged.
2. **A `<chip>` with a `.kicad_mod` footprint gets no ports.** The footprint's
   pads don't create ports. Every pad you want to connect must be named in
   `pinLabels` (`pin1`, or a "ball name" like `A5` for USB-C). Otherwise the
   error is "does not have pin … It has no ports".
3. **A pin with several separate pads silently loses its net. This is the
   worst one.** The ESP32-S3-WROOM-1 has a 3×3 array of separate pads all
   numbered 41 (GND). tscircuit creates a PCB port only when the pads sharing a
   number overlap (`areAllPcbPrimitivesOverlapping` in core). Otherwise it
   files `source_ambiguous_port_reference`, and that error didn't show up in
   the build output or in `circuit.json`. The build said "1 passed", and pin 41
   wasn't on GND in the export. Only the netlist compare caught it.
   *Workaround:* a copper-only bridge pad "41" over the array, with no mask or
   paste, so the 9-pad stencil is unchanged
   (`scripts/import-footprints.sh`). The same thing would hit any QFN with a
   split thermal pad.
4. **The KiCad export loses footprint names and part-number field names.**
   Every footprint comes out as `tscircuit:chip`, `tscircuit:resistor` and so
   on, instead of `WIRELM-SMD_ESP32-S3-WROOM-1`. The LCSC number is written as
   `Supplier Part Number`. Both cause friction for a KiCad-centric workflow:
   footprint library links, BOM tooling, and JLC's KiCad plugin, which wants
   `LCSC`.
5. **The default routing policy skips routing.** With more than 50 connections
   it routes nothing unless `routeRemaining` is set, and the build reports
   124 errors.
6. **Automatic placement is unusable here** (see Layout above).
7. **The build output is very noisy.** One clean build prints ~150 warnings:
   no courtyard on imported footprints, pins with no `pinAttributes`, net
   labels overlapping in the auto-schematic, "no `<schematicsheet>`", and so
   on. Use `--ignore-warnings` to hide them.
8. **Version churn is extreme.** The packages are still 0.0.x after 2.5 years,
   and `tscircuit` publishes **~400–700 npm releases a month**, several a
   day. `tsci init` writes `"tscircuit": "latest"` into `package.json`. I
   pinned an exact version. Expect behaviour changes on every bump.
9. **Issues get auto-closed.** Many issues are closed by a bot as
   `no-issue-activity` instead of being fixed. For example, the USB-C
   schematic-symbol issue #3085 and "Document importing kicad_mod files
   directly" #981 were both auto-closed.
10. **Nothing filed upstream.** I didn't file issues for 1–5: that would need
    a GitHub account acting for you, so it's left to you.

## Accounts and cloud services

Nothing in this port needs an account or network after `bun install`. The Nix
check proves it, since it builds and routes in the sandbox. These tscircuit
features do reach out, and I avoided them:

| Feature | What it uses |
|---|---|
| **Parts engine** | On by default; `--disable-parts-engine` turns it off. It's how unpinned passives get a part and how `jlcpcb:C123` footprints load. It calls tscircuit's hosted JLC search, `jlcsearch.tscircuit.com`. Without the flag, a build of unpinned parts needs network. |
| `kicad:Library/Footprint` strings | Fetched from `kicad-mod-cache.tscircuit.com`, not from the KiCad library on disk. I used local `.kicad_mod` imports instead. |
| `tsci import` / `tsci search` | Network: JLC, EasyEDA, the tscircuit registry. I didn't use them in the port and didn't test whether they need a login. |
| `tsci push`, `tsci login`, the registry at tscircuit.com, `tsci quote` | Account. Not used. |

The core tool (MIT, local CLI, local autorouter, KiCad export) works fully
offline. That's the key difference from atopile 0.15, where the picker needs a
sign-in.

## Project health

| | |
|---|---|
| License | MIT, for `tscircuit/tscircuit`, `core`, and the CLI. |
| Who's behind it | tscircuit Inc. Seve Ibarluzea (`seveibar`) is by far the top human committer on `core` (~1.3k commits; next is ~475). Development leans heavily on paid bounties from many outside contributors. |
| Activity | Extremely active. `core` and `tscircuit` were both pushed to today (2026-12-23). npm releases per month: 172 / 364 / 434 / 538 / 466 / 699 / 513 for 2026-05 → 2026-11. |
| Popularity | `tscircuit/tscircuit` has ~3.2k stars. `core` has 228 open issues. |
| Bus factor | Moderate. It's company-backed with one dominant maintainer, but the code is MIT and the build is fully local. If the company pivots the way atopile did, the pinned packages keep working. You'd lose the parts engine, the CDN footprints and the registry. This port doesn't use them. |
| Lock-in | Low for the design: it's TSX, and the footprints are your own `.kicad_mod` files. Circuit JSON is an open format. The KiCad export works, but it's lossy (see friction 4). |
| Agent support | Good. `tsci init` installs a Claude Code skill (`.claude/skills/tscircuit`, ~1.4k lines of docs: elements, CLI, footprints, workflow). It's gitignored here and was not committed. The CLI is also built for agents, with `tsci check …` and `tsci inspect footprint`. |

## Verdict for you: 6/10

**Good for you:**
- Code-first, real TypeScript.
- MIT licensed, with a fully local and offline build. That fits a sandboxed
  Nix check, and this port proves it.
- Very agent-friendly.
- It took your existing KiCad footprints and reached a netlist MATCH with
  little code.
- The autorouter turned out a DRC-clean (apart from the USB-C footprint's
  inherent errors) and complete board on your own placement in 13 s.

**Against:**
- It wants to own the layout. There's no path that preserves your KiCad
  routing, and its own autoplacement and routing quality are prototype grade.
- The KiCad export is lossy: footprint names and the LCSC field are lost.
- It silently dropped a GND pin (friction 3), which is exactly the kind of bug
  you only catch with a netlist diff like `netlist.py`.
- Release churn is hard to trust: 0.0.x, several releases a day, and
  bot-closed issues.
- npm in Nix costs an 838 MB fixed-output dependency blob with per-system
  hashes.

It beats atopile on openness and infrastructure risk. It's worse than atopile
on electrical modelling (no constraint solving or interface types) and on fit
with a "lay out in KiCad" workflow.
