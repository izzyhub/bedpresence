# Zener port: notes

## Current verified workflow

Zener is now the main design, and its circuit has moved on from the port
described here: a TLV75901 LDO, ESD clamps and a boot button were added, and
the TC2050 header was removed.

Run `nix build .#checks.x86_64-linux.zener`. The reviewed board and
manufacturing files appear in `result/review/`. See the [verification
guide](elec/catalog/README.md) for check details and limitations.

The board now sets the reference widths and clearances explicitly. Local
typed wrappers in `zener/components/Passives/` pick the part from the vendored
catalog by value and package (via the generated `zener/catalog.zen`) and use
the original footprints and embedded STEP models. They cover the fields used here and
omit the generic modules' SPICE models and inferred ratings. USB1 A1, B1
and B12 again use solid zone connections. After refilling, all 30 multi-pin
nets match, with zero unconnected items and just the four existing USB1
hole clearances. The exported PCB remains the authority for the TC2050
unused pads because the compiler's separate .net file merges them.

---

## Original evaluation archive

The following notes describe the initial port before these changes. Use
the workflow above for current commands, measurements and limitations.

Branch `port/zener`. This is an evaluation of [Diode's Zener](https://github.com/diodeinc/pcb)
(`pcb` CLI, v0.4.119) as a replacement for atopile. The port is in `zener/`. The atopile
sources (`elec/src`, `ato.yaml`) and the atopile layout (`elec/layout/default`) are unchanged.

## TL;DR

- **Connectivity matches.** The board has the same 42 parts (same MPNs), the same reference
  designators and the same nets. `netlist.py compare` prints **MATCH**, both on the
  Zener-generated board and on the committed layout.
- **The hand-routed layout carried over.** A ~100-line script re-keys the atopile `.kicad_pcb`
  to Zener's instance paths. After that, `pcb layout` swaps in the Zener footprints in place
  and keeps every position, track, via and zone. The result has 0 unconnected items and 6 DRC
  errors (the atopile board has 4).
- **Everything runs offline, with no account and no cloud.** That covers build, layout, fmt,
  fix and the netlist. It's a sandboxed `nix flake check` (`checks.zener`).
- **Verdict: 7.5/10 for you** (details at the end).

## What was ported, and how

```
zener/
  pcb.toml                    workspace + board manifest (no dependencies: stdlib only)
  Bedpresence.zen             the board: rails, the 4 channels, ESP32, USB, LDO, TC2050, holes
  modules/
    FsrChannel.zen            digipot rheostat + limit R + RC filter + terminal (x4)
    Esp32S3.zen               WROOM-1 + decoupling + EN pullup/RC + EN button, GPIO pass-through
    Ldo3v3.zen                AMS1117-3.3 + in/out caps
    UsbC.zen                  KH-TYPE-C-16P + CC Rd resistors
  components/<part>/          one .zen per part, with its .kicad_sym and .kicad_mod (STEP embedded)
  layout/Bedpresence/         KiCad project: the atopile layout, adopted (see Layout)
  tools/adopt_atopile_layout.py   one-off migration script for that layout
```

- **Parts.** The symbols and footprints are copied from the atopile `parts/` dirs. Each
  component sets `Part(mpn=, manufacturer=)`, plus an `LCSC` property on the custom parts.
  The passives use the stdlib generics (`@stdlib/generics/Resistor.zen` etc.) with the MPN and
  manufacturer that atopile's picker chose (for example `0402WGF4021TCE` for the 4.02k
  limiter).
- **Reference designators.** Zener assigns refdes itself. It takes a hint from refdes-shaped
  instance names in a *non-leaf* path segment, so `Resistor(name="R8")` becomes `R8`. The
  four channels share one module, so `FsrChannel` takes `n` (1-4) and builds its children's
  names from it: `U{n}`, `R{3+n}`, `R{7+n}`, `C{5+n}`, `C{9+n}`, `P{n}`. That's the only
  wart in the source.
- **Channel wiring** is a loop in the board file:

  ```python
  CHANNELS = [(11, 1), (15, 2), (16, 4), (17, 5)]  # (CS GPIO, ADC1 GPIO)
  gpio = {"IO12": SPI_SCK, "IO13": SPI_MOSI}
  for i, (cs_pin, adc_pin) in enumerate(CHANNELS):
      n = i + 1
      cs = Net("FSR%d_CS" % n)
      adc = Analog("FSR%d_ADC" % n)
      FsrChannel(name="FSR%d" % n, n=n, V3V3=V3V3, GND=GND, ADC=adc,
                 SPI=Spi("FSR%d_SPI" % n, CS=cs, MOSI=SPI_MOSI, CLK=SPI_SCK))
      gpio["IO%d" % cs_pin] = cs
      gpio["IO%d" % adc_pin] = adc
  Esp32S3(name="MCU", V3V3=V3V3, GND=GND, USB=USB, JTAG=JTAG, **gpio)
  ```

  The atopile version repeats a 14-line block four times.
- **Typed nets and interfaces** come from the stdlib: `Power(voltage=...)`, `Ground`, `Spi`,
  `Jtag`, `Usb2` (a diff pair with 90 ohm impedance metadata) and `Analog`. Rails carry
  voltage ranges, which are checked at the io boundary. For example, the LDO's `VIN` is
  declared `4.75V to 15V` and fed 5V.
- **Faithful to the board, not to the atopile names.** The atopile ESP32 module calls
  IO11/IO13 "spi2 mosi/miso", but the top level wires the pots' MOSI to IO13 and CS1 to IO11.
  The port wires the pins the board really uses, IO12 SCK, IO13 MOSI and CS on
  IO11/15/16/17, and drops the misleading `spi2`/`i2c` aliases.

## Verification

Run on the committed layout, which is also what `checks.zener` runs:

```
$ python3 elec/tools/netlist.py compare elec/layout/default/default.kicad_pcb \
    zener/layout/Bedpresence/Bedpresence.kicad_pcb
  C1: candidate has no LCSC (ref C15850)
  ... (one such line per part, 42 in all; see "LCSC" under friction)
nets: 30 in reference, 30 in candidate, 30 identical

MATCH
```

A freshly generated board (`rm -rf zener/layout && nix run .#zener-build`) gives the same
result. The generated `default.net` (KiCad netlist) shows one extra net, `U5.NC_TC2050_NC`
(`U5.7 U5.9`); see friction #7. The `.kicad_pcb` keeps those pins separate, which is correct.

## How to build

```sh
nix develop                 # has `pcb` (= pcbc 0.4.119), KiCad, ...
cd zener
pcb build Bedpresence.zen   # evaluate + checks
pcb layout --no-open Bedpresence.zen   # sync layout/Bedpresence/Bedpresence.kicad_pcb
pcb bom --offline Bedpresence.zen      # BOM table
pcb fmt . ; pcb fix .       # formatter / autofixes

nix run .#zener-build       # build + layout from the repo root
nix build .#checks.x86_64-linux.zener   # the CI check
```

`checks.zener` runs sandboxed and offline. It runs `pcb build`, then `pcb layout`, and
fails if the committed layout changed, so the layout can't drift from the source. Then it
runs `netlist.py compare`, which must print MATCH, and saves a DRC report as an output.
`nix flake check` still fails only on the known `drc` check (4 USB-C hole-clearance errors).

### Nix packaging (`nix/pcbc.nix`)

- `pcb` isn't in nixpkgs. The `pcb` attribute there is an unrelated, removed package.
- Upstream has a `flake.nix` (crane + rust-overlay), but its `pcbc` wraps
  `python312Packages.kicad`. That isn't in the binary cache, so building it starts compiling
  wxPython and KiCad for Python 3.12. I stopped that build. Upstream's Nix support also
  breaks now and then: [#1658](https://github.com/diodeinc/pcb/issues/1658) (the flake failed
  at v0.4.103).
- **What I did:** `rustPlatform.buildRustPackage` builds `-p pcbc` from the `v0.4.119` tag,
  with a `cargoHash` (the git dependencies are pinned in Cargo.lock), so the build needs no
  network.
  - **Rust 1.100** comes from `rust-overlay` (a new flake input that follows nixpkgs).
    nixpkgs has 1.99.1, and the code uses `str::trim_suffix` and `bool::toggle`, both
    stabilised in 1.100. I tried `RUSTC_BOOTSTRAP` feature flags first; that turned into
    whack-a-mole.
  - **Native libraries:** `aws-lc`, `zstd` and `sqlite`, which nixpkgs' cargo hook links from
    the system.
  - **KiCad:** it's found through `KICAD_PYTHON_INTERPRETER`, `KICAD_CLI` and `KICAD_PCBNEW`,
    using nixpkgs' cached `python3Packages.kicad` and `kicad-small`.
  - **Stdlib:** copied to `$out/lib/std`, where `pcbc` looks for it next to its executable.
  - The derivation also adds a `pcb -> pcbc` symlink.
- Upstream's real `pcb` binary is a *launcher*. It reads `pcb-version = "0.4"` and checks the
  network for the newest 0.4.x on every run. If that's missing, it downloads a generic Linux
  toolchain. It's skipped entirely here, because `pcbc` is the toolchain.
- A cold build takes about 13 minutes on this machine (around 900 crates; the workspace
  vendors ruff, starlark-rust and buck2 crates). The CI runners will do this once and then
  cache it.

## Layout

`pcb layout` generates a `.kicad_pcb` and syncs it on later runs. Sync matches footprints by
a `Path` field and a KIID path (`uuid5(URL, instance path)`). It's text-level, takes
milliseconds, is idempotent (two runs give byte-identical output) and keeps your placement
and routing. It also groups the footprints of each module (FSR1..4, MCU, LDO, USB_IN).

**Adopting the atopile layout.** atopile boards have neither field, and `pcb import` wants a
KiCad schematic or project. So `zener/tools/adopt_atopile_layout.py` does it by hand:

1. Copy the atopile board.
2. For each footprint, look up the Zener component with the same refdes, then add its
   `Path` and KIID path.
3. Drop the atopile-only fields.

`pcb layout` then reports 42 `FP_REPLACE` (library footprint swapped in place), 53 net
renames, 4 removed atopile groups and 7 Zener module groups. All 42 footprints stay exactly
where they were, all 375 tracks and the vias and zones are kept, and nothing is unconnected.

**DRC** (`kicad-cli pcb drc --refill-zones`, KiCad 10.0.9), errors only:

| error | atopile board | Zener board | why |
|---|---|---|---|
| hole_clearance (USB-C) | 4 | 2 | known footprint issue; Zener's rules set min hole clearance 0.2mm vs 0.25mm |
| starved_thermal (USB1 A1/B12) | 0 | 2 | after the footprint swap, those USB-C GND pads get a 1-spoke thermal |
| clearance (C9 pad to FSR4.SENSE track, 0.11 < 0.16mm) | 0 | 1 | stdlib `C_0402_1005Metric` pads are larger than atopile's `C0402` |
| courtyards_overlap (C10/C11) | 0 | 1 | same: stdlib 0402 courtyard is larger |

These are a couple of minutes of nudging in KiCad. I didn't hand-route anything. With the
stale zone fill (before the refill) there were 23 more zone clearance errors. The saved board
has the zones refilled.

## Friction, bugs and workarounds

1. **Not packaged for Nix; upstream's flake is heavy.** See the Nix section. You'll own
   `nix/pcbc.nix` and bump `version`, `hash` and `cargoHash` yourself. Upstream releases
   every 1-3 days, but the 0.4 lane is meant to stay compatible, so you can bump rarely.
2. **Reference designators aren't first class.** Upstream's agent skill says outright: "exact
   source-reference preservation is not supported". Hints only work in a non-leaf path
   segment, so a module that should land on specific numbers needs a parameter like `n`.
   Open issue: [#1311](https://github.com/diodeinc/pcb/issues/1311) (stale references after
   renumbering).
3. **The atopile part files needed repairs.** They are atopile bugs, but you'd hit them
   migrating anything from atopile:
   - **Symbols:** circles are written as `(center)(end)` instead of `(radius)`, which
     KiCad's schema doesn't allow and `pcb` rejects with a clear error. Unit symbols are
     misnamed, and some numbers are written as `-0` (`pcb fix` fixed those).
   - **Footprints:** the M3 mounting hole had `(tags "m" "o" "u" ...)`, which KiCad itself
     can't load. The TC2050 footprint had keepouts that flag its own pads.
   - **TC2050 symbol:** atopile used the footprint as the symbol, so I wrote one.
   - **Lint:** `pcb build -Wstyle` still lists cosmetic style lints on these symbols (off
     grid, 0-width outline). Those only matter for publishing to a registry.
4. **LCSC numbers don't come out as `LCSC`.**
   - The stdlib generics have no way to set extra fields: module-level `properties=` isn't
     forwarded to the child component. So the passives carry only MPN and manufacturer.
   - On custom components, `properties={"LCSC": ...}` is written as `Lcsc` (title-cased),
     which `netlist.py` doesn't see (hence the "no LCSC" notes). Check whether your JLC
     tooling matches it case-insensitively.
   - Zener's model is MPN-first, with sourcing through Diode's API.
5. **Stdlib passives use KiCad's standard footprints** (`R_0402_1005Metric`) rather than
   atopile's `R0402`/`C0402`. That's fine for a new board, but here it caused the 2 new DRC
   errors after adoption. Wrapping the atopile footprints in custom components would avoid
   it, at the cost of not using the generics.
6. **`Board(layers=2)` owns the design rules.** The sync replaced the board's clearances with
   Zener's 2-layer defaults (clearance 0.2 to 0.16mm, hole clearance 0.25 to 0.2mm, copper to
   edge 0.5 to 0.4mm). You can override this with `Board(config=...)`, but you'd better know
   it happens.
7. **KiCad netlist bug:** `default.net` merges the TC2050's two unused pins (7, 9) into a
   single net `U5.NC_TC2050_NC`. They're auto-wired `NotConnected` from the symbol's
   `no_connect` pins. The `.kicad_pcb` correctly leaves them separate. It's harmless here,
   but wrong. I found no existing upstream issue and didn't file one.
8. **FP_REPLACE takes the library footprint over the board copy.** That's what you want
   going forward, but local edits made in KiCad are lost; that's how the TC2050 keepouts came
   back. `--sync-footprints` controls when this happens.
9. **Cosmetic issues.** `pcb layout` prints "layout updated" even when nothing changed. The
   first `pcb build` writes a `.pcb/` stdlib copy into the workspace; it's gitignored by the
   upstream template, which I copied.

Things that were **better than expected**:

- **Diagnostics:** the errors are rustc-style, with source spans and a fix hint, and
  `pcb fix` repairs some of them.
- **Lints:** `-Wstyle` caught redundant net names, and I took those fixes.
- **Speed:** build and layout take well under a second.
- **Layout sync** is idempotent and text-level, so the diffs are reviewable.
- **3D models:** `pcb embed-step` puts STEP models inside footprints, so the 3D view works
  without `${KIPRJMOD}` paths. The component dirs are 2.3 MB total.
- **Agent-friendly:** upstream ships [agent skills](https://github.com/diodeinc/pcb/tree/main/skills)
  (`zener-language`, `importing-kicad-projects`, `librarian`, ...) and `pcb lsp`, and the
  language is Starlark (Python-shaped), which Claude writes fluently. My first build had
  correct connectivity once the part files parsed.

## Accounts, cloud and sign-in

- **No account needed:** `build`, `layout`, `fmt`, `fix`, `bom --offline`, `embed-step`,
  and DRC (all tested here). No account was created.
- **Contacts Diode's API without sign-in:** `pcb bom` (without `--offline`) sent the BOM's
  MPNs to Diode's API and printed availability and price ($16.05 per board). The launcher's
  update check also goes there; under Nix, `pcbc` doesn't do that.
- **Needs `pcb auth login` (a Diode account), from the code:** `pcb quote`, sandboxes and
  `diode://` links, datasheet `pcb scan`, private git access to their registry
  (`code.diode.computer`) and the service-account CI flow. I didn't try any of these.
- Packages can be plain git URLs (`github.com/org/repo/...`), so you aren't tied to their
  registry. This board uses only the stdlib.

## Project health

- **License:** MIT, for the compiler, the stdlib and the docs.
- **Who:** Diode Computers, Inc. (diode.computer). They sell the cloud side (sourcing,
  quoting, sandboxes); the compiler is open.
- **Activity:** about 1,075 commits in the last 6 months. There have been 119 patch releases
  in the 0.4 lane, often several a week (v0.4.115 to v0.4.119 shipped 16-18 Dec 2026). There
  are 31 open issues and 559 stars.
- **Bus factor:** low. One person (Akhil Velagapudi) wrote about 70% of commits in the last 6
  months; there are 2-3 regular human contributors plus bots.
- **Lock-in risk:** moderate-low. The source is Starlark plus KiCad files; layouts are plain
  KiCad and the MIT compiler builds from source under Nix. If Diode pivots the way atopile
  did, you keep a working, pinned toolchain. What you'd lose is the sourcing API and the
  registry, and this board uses neither.

## Lines of code (non-blank, non-`#` lines)

| | atopile | Zener |
|---|---|---|
| top level | 123 (`bedpresence.ato`) | 39 (`Bedpresence.zen`) |
| subcircuits | 244 (esp32-s3, ams1117, usb-c, TC2050, digipot, buttons) | 172 (`modules/`) |
| part definitions | 134 (generated by `ato create part`) | 177 (hand-written, mostly pin maps and docstrings) |

The Zener counts include docstrings, which explain the circuit (for example why the 4.02k
limiter exists); the atopile files keep that in `#` comments. The real gain is the top level:
a loop instead of four pasted blocks, and named `io()` boundaries instead of `~` between
deep paths such as `digi_pot1.pot.PW0`.

## How it reads

The code is Python-shaped and explicit:
`Resistor(name="R8", value="4.02k 1%", package="0402", P1=V3V3, P2=POT_A)`. Each module
declares its interface at the top with typed `io()` and `config()`, and connections are
keyword arguments rather than a separate `~` statement per pin. Loops, dicts, comprehensions
and functions all work, because it's real Starlark. The cost is that it's less declarative
than ato: there's no constraint solver picking parts from tolerance ranges, so you name the
MPN or let the generics' BOM matching do it.

## Verdict for you: 7.5 / 10

It's code-first, it builds offline and reproducibly under Nix, and the layout stays in plain
KiCad with a sync that kept your existing hand routing. Agents write it well. Points off:

- the low bus factor and a company whose business is the cloud side;
- a toolchain you have to package and bump yourself (Rust 1.100, an about 13 minute cold
  build);
- reference designators that are only hints;
- the LCSC-field awkwardness.

Unlike atopile, nothing in the core loop depends on Diode's servers staying up.
