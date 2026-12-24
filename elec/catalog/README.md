# Board checks and vendored parts

Run from the repository root with Python 3 and KiCad 10 in the Nix shell.
The verifier writes a new directory and leaves the input board alone.

```sh
python3 elec/tools/test_verification.py
python3 elec/tools/verify.py elec/layout/default/default.kicad_pcb build/review-01
```

For the checked outputs from CI, run the command on the corresponding branch.

| Branch | Command on x86_64 Linux | Review directory |
| --- | --- | --- |
| main | `nix build .#checks.x86_64-linux.drc` | `result/` |
| port/zener | `nix build .#checks.x86_64-linux.zener` | `result/review/` |
| port/tscircuit | `nix build .#checks.x86_64-linux.tscircuit-layout` | `result/review/` |

The tscircuit check runs `tscircuit/scripts/finish.py` before verification.
Use the resulting KiCad board for review. Raw `tsci` exports still contain
the temporary pad 41 bridge, programming contact paste and a single-layer
antenna keepout. The script targets the pinned exporter and fails if its
expected edits change. Review these workarounds after any upgrade.

## What to review

- `board.kicad_pcb` has refilled zones. The verifier uses the reference
  `default.kicad_pro` rules for every compiler and preserves title variables.
  All 30 multi-pin nets are specified independently by physical pin in
  `elec/tools/bedpresence.py`. The outline and two-layer antenna keepout
  are relative to U7. Placement of other parts remains editable.
- `drc.json` retains warnings and errors. CI accepts at most one existing
  USB1 NPTH clearance per contact A4/A9 (0.2225 mm) and B1/B12 (0.1901 mm),
  with no reduction in gap. Other errors and unconnected items fail.
  `nix run .#drc` remains strict and exits nonzero on the existing board.
  Resolve or confirm these gaps with the fabricator before ordering.
- The verifier checks nine Gerber files for completion. Every pad on the
  front and back mask and paste layers must be flashed exactly once at its
  position and size, including mask and paste margins, and nothing else may
  be flashed. This covers U7's exposed ground lands and the bare U5 contacts,
  which must have no paste. Every via and pad hole, including slot ends, must
  appear at its position and diameter in the plated or unplated drill file.
  The readers take units and precision from the file headers and compare
  within 2 µm (5 µm for drills), so a KiCad upgrade that only changes
  formatting passes. Output they cannot interpret, such as a new aperture
  macro, fails with a message naming it: extend the reader in `verify.py`
  instead of loosening a comparison. `kicad-version.txt` records the KiCad
  that produced the outputs. Inspect the Gerbers in a viewer for copper,
  silkscreen, routing and registration. F.svg and mirrored
  B.svg show each side's copper and silkscreen.
- `bom.csv` and `placement.csv` cover 37 populated references, including
  through-hole connectors. U5 and H1–H4 are footprint-only. `positions.csv`
  is the raw KiCad export. Positions use KiCad absolute millimetres with Y
  negated and rotation in degrees. Check assembler-specific rotations, origin,
  stock and placement requirements. The checks do not model RF, voltage
  drop, USB impedance, noise or component tolerances.

## Updating the catalog

`parts.json` keys orderable parts by MPN and records manufacturer, supplier
ID, nominal value with tolerance where available, and footprint key.
Footprint-only records use the land pattern name. `assembly.json` assigns
board references to these keys. They drive the review BOM and are checked
against compiler outputs.

On the Zener board the catalog is also the source: `elec/tools/sync_catalog.py`
generates `zener/catalog.zen`, which every Zener component loads for its MPN,
manufacturer, LCSC number and land pattern. The passives are chosen from it
by value and package. A call site gives the value the circuit needs, such as
`value="5.1k 5%"`, and the one catalog part within it is used; a tighter
tolerance is accepted. To change or add a part, edit `parts.json` and run
`nix run .#zener-build`. The `zener` check fails if `catalog.zen` is out of
date. The atopile sources in `elec/src/parts` still carry their own copies,
which the board check compares with the catalog.

`footprints.json` records the reviewed KiCad land patterns, separate from
assembly and routing. Each ordinary row gives layer, number and pad type
(on copper), local X/Y, width, height, angle, shape and corner ratio.
Drill rows give number, plating type, local X/Y, drill dimensions and angle.
Measurements use millimetres rounded to six places. Equivalent rotated
apertures and split paste primitives normalize to the same representation.
Unsupported shapes or offset drills require extending the checker.

To propose a baseline from a reviewed board with distinct footprint names,
generate a separate file and inspect the diff before accepting any changes.

```sh
mkdir -p build
python3 elec/tools/footprints.py elec/layout/default/default.kicad_pcb > build/patterns.json
diff -u elec/catalog/footprints.json build/patterns.json
```

For a new project copy the needed part and land pattern records, write a new
assembly map and replace the board-specific checks, Gerber expectations and
manufacturing rules. Start with no clearance exceptions. The generic
`netlist.py` and `footprints.py` run without KiCad or a framework.
Netlist comparison requires matching component inventories, supplier IDs
where specified and PCB pad counts. It rejects mixed nets within one pad
number. Use `compare --strict-singletons` to also require identical sets of
individually labelled pins. The default tolerates exporters that leave
unused pins bare. Schematic netlists cannot prove physical pad counts.

Keep the files vendored while they are small. If several boards begin
receiving the same part corrections, move the reusable records, library
files and generic checks into a versioned repository. Keep each board's
assembly, rules and electrical expectations local and pin the shared revision.
