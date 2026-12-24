#!/usr/bin/env python3
"""Extract footprint placement from the hand-laid-out KiCad board.

Writes {ref: {pcbX, pcbY, pcbRotation, layer}} plus the board outline in
tscircuit's frame: millimetres from the board centre, +y up (KiCad is +y
down from the page origin). Rotation is visual counter-clockwise in both.

Usage (repo root):
  python3 tscircuit/scripts/extract-placement.py \
      elec/layout/default/default.kicad_pcb > tscircuit/reference-placement.json
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "elec", "tools"))
from netlist import child, children, parse_sexpr  # noqa: E402


def main(path):
    tree = parse_sexpr(open(path, encoding="utf-8").read())
    edge = next(r for r in children(tree, "gr_rect") if child(r, "layer")[1] == "Edge.Cuts")
    (x0, y0), (x1, y1) = (map(float, child(edge, k)[1:3]) for k in ("start", "end"))
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

    parts = {}
    for fp in children(tree, "footprint"):
        props = {p[1]: p[2] for p in children(fp, "property") if len(p) >= 3}
        at = child(fp, "at")
        x, y = float(at[1]), float(at[2])
        rot = float(at[3]) if len(at) > 3 else 0.0
        parts[props["Reference"]] = {
            "pcbX": round(x - cx, 4),
            "pcbY": round(cy - y, 4),
            "pcbRotation": rot % 360,
            "layer": "bottom" if child(fp, "layer")[1] == "B.Cu" else "top",
        }

    out = {
        "board": {"width": round(abs(x1 - x0), 4), "height": round(abs(y1 - y0), 4)},
        "parts": dict(sorted(parts.items())),
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "elec/layout/default/default.kicad_pcb")
