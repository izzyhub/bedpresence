#!/usr/bin/env python3
"""Turn tscircuit's exported .kicad_pcb into elec/tools/netlist.py's JSON form.

netlist.py can read the .kicad_pcb directly, but it looks for the part number
in an "LCSC" property and tscircuit writes it as "Supplier Part Number". This
copies it across so `netlist.py compare` checks the LCSC parts too.

Usage: netlist-json.py <tscircuit.kicad_pcb> > out.json
"""

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "elec", "tools"))
from netlist import children, load_kicad_pcb, parse_sexpr  # noqa: E402


def main(path):
    comps, nets = load_kicad_pcb(path)
    tree = parse_sexpr(open(path, encoding="utf-8").read())
    for fp in children(tree, "footprint"):
        props = {p[1]: p[2] for p in children(fp, "property") if len(p) >= 3}
        ref = props.get("Reference")
        if ref in comps:
            comps[ref]["lcsc"] = props.get("Supplier Part Number", "")
    json.dump(
        {"components": comps, "nets": {n: sorted(p) for n, p in sorted(nets.items())}},
        sys.stdout,
        indent=1,
    )


if __name__ == "__main__":
    main(sys.argv[1])
