#!/usr/bin/env bash
# Copy the KiCad footprints the atopile design uses into tscircuit/footprints/,
# re-saved by KiCad (`kicad-cli fp upgrade`).
#
# Why re-save: atopile's footprint writer ("faebryk_convert") emits
# `(locked no)` inside fp_circle/fp_arc and both `(layer ..)` and `(layers ..)`
# on fp_line. KiCad accepts that; tscircuit's kicad_mod parser (kicadts) throws
# `Class "locked" not registered for parent "fp_circle"`. A round-trip through
# KiCad's own writer gives files both tools read.
#
# The passive footprints (R0402/C0402/C0805) come from atopile's part picker
# output, which is gitignored (elec/src/parts/{UNI_ROYAL,Samsung}_*). Point
# PICKED at a checkout where `ato build` has run if this one has none.
#
# Run from the repo root inside `nix develop` (needs kicad-cli).
set -euo pipefail
src=elec/src
picked=${PICKED:-$src/parts}
out=tscircuit/footprints
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/in.pretty"
cp \
  "$src"/parts/[A-Z]*/*.kicad_mod \
  "$src"/programming-headers/elec/src/TC2050/TAG-CONNECT_TC2050-IDC.kicad_mod \
  "$tmp/in.pretty/"
cp "$picked"/UNI_ROYAL_0402WGF1001TCE/R0402.kicad_mod \
  "$picked"/Samsung_Electro_Mechanics_CL05B104KO5NNNC/C0402.kicad_mod \
  "$picked"/Samsung_Electro_Mechanics_CL21A106KAYNNNE/C0805.kicad_mod \
  "$tmp/in.pretty/"
kicad-cli fp upgrade --force -o "$tmp/out.pretty" "$tmp/in.pretty"
mkdir -p "$out"
cp "$tmp"/out.pretty/*.kicad_mod "$out/"
# KiCad refuses to load this one as a library ("Unable to load library", probably because its
# footprint name contains a ':'), but tscircuit reads it as-is.
cp "$src"/atopile/mounting-holes/parts/MountingHole_3_2_M3_Pad/MountingHole_3.2_M3_Pad.kicad_mod "$out/"

# tscircuit maps a pin to its pads only if those pads overlap; the WROOM-1's
# 3x3 array of separate GND pads ("41") gets no PCB port at all, so pin 41
# silently drops off the GND net. Bridge the array with one copper-only pad
# "41" for routing only. scripts/finish.py removes it to recover the
# original nine mask openings before KiCad refills the ground planes.
python3 - "$out/WIRELM-SMD_ESP32-S3-WROOM-1.kicad_mod" <<'PY'
import sys
path = sys.argv[1]
text = open(path).read().rstrip()
assert text.endswith(")")
bridge = '\t(pad "41" smd rect\n\t\t(at -1.5 -1.17)\n\t\t(size 3.7 3.7)\n\t\t(layers "F.Cu")\n\t)\n'
open(path, "w").write(text[:-1] + bridge + ")\n")
PY
ls "$out"
