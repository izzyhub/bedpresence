#!/usr/bin/env python3
"""
netlist.py - dump a board's components/connectivity, or compare two boards.

Connectivity is compared as a *partition of pads*: two designs match when the
same (reference, pad) pairs are grouped together, whatever the nets are called.
Components are matched by reference designator, so a port must keep the
reference board's designators (R1..R11, C1..C14, U1.., ...).

Inputs (by extension):
  .kicad_pcb  pads carry their net:  (pad "1" ... (net "name")) / (net 3 "name")
  .net        KiCad s-expression netlist: (net (name ..) (node (ref R1) (pin 1)))
  .json       {"components": {"R1": {"lcsc": "C25744", "footprint": "R0402"}},
               "nets": {"any-name": [["R1", "1"], ["U7", "2"]]}}
              ("components" is optional; it's the escape hatch for tools whose
              native output is neither of the above.)

Usage:
  python elec/tools/netlist.py dump [board]            # human-readable dump
  python elec/tools/netlist.py json [board]            # the .json form above
  python elec/tools/netlist.py compare <ref> <candidate>   # exit 1 on mismatch
Default board: elec/layout/default/default.kicad_pcb
"""

import json
import re
import sys
from collections import defaultdict

DEFAULT = "elec/layout/default/default.kicad_pcb"
TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def parse_sexpr(text):
    stack, cur = [], []
    for tok in TOKEN.findall(text):
        if tok == "(":
            stack.append(cur)
            cur = []
        elif tok == ")":
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(tok[1:-1].replace('\\"', '"') if tok.startswith('"') else tok)
    return cur[0] if len(cur) == 1 else cur


def children(node, head):
    return [c for c in node if isinstance(c, list) and c and c[0] == head]


def child(node, head):
    found = children(node, head)
    return found[0] if found else None


def load_kicad_pcb(path):
    tree = parse_sexpr(open(path, encoding="utf-8").read())
    # KiCad <=8 numbers nets in a table; atopile/KiCad 9+ store names on pads.
    netnames = {n[1]: n[2] for n in children(tree, "net") if len(n) >= 3}
    comps, nets = {}, defaultdict(set)
    for fp in children(tree, "footprint"):
        props = {p[1]: p[2] for p in children(fp, "property") if len(p) >= 3}
        ref = props.get("Reference")
        if not ref:
            continue
        comps[ref] = {
            "footprint": fp[1].split(":")[-1],
            "lcsc": props.get("LCSC", ""),
            "value": props.get("Value", ""),
            "atopile_address": props.get("atopile_address", ""),
        }
        for pad in children(fp, "pad"):
            net = child(pad, "net")
            if not net or len(net) < 2:
                continue
            name = net[-1] if len(net) >= 3 else netnames.get(net[1], net[1])
            if name == "" or name.startswith("unconnected-"):
                continue
            nets[name].add((ref, str(pad[1])))
    return comps, nets


def load_kicad_net(path):
    tree = parse_sexpr(open(path, encoding="utf-8").read())
    comps, nets = {}, defaultdict(set)
    for comp in children(child(tree, "components") or [], "comp"):
        ref = child(comp, "ref")[1]
        fields = {f[1][1]: f[2] for f in children(child(comp, "fields") or [], "field")
                  if len(f) >= 3 and isinstance(f[1], list)}
        fpn = child(comp, "footprint")
        comps[ref] = {
            "footprint": fpn[1].split(":")[-1] if fpn else "",
            "lcsc": fields.get("LCSC", ""),
            "value": (child(comp, "value") or ["", ""])[1],
        }
    for net in children(child(tree, "nets") or [], "net"):
        name = child(net, "name")[1]
        nodes = {(child(n, "ref")[1], str(child(n, "pin")[1])) for n in children(net, "node")}
        if name.startswith("unconnected-") and len(nodes) <= 1:
            continue
        nets[name] |= nodes
    return comps, nets


def load_json(path):
    data = json.load(open(path, encoding="utf-8"))
    nets = defaultdict(set)
    for name, nodes in data["nets"].items():
        nets[name] |= {(str(r), str(p)) for r, p in nodes}
    return data.get("components", {}), nets


def load(path):
    if path.endswith(".kicad_pcb"):
        return load_kicad_pcb(path)
    if path.endswith(".net"):
        return load_kicad_net(path)
    if path.endswith(".json"):
        return load_json(path)
    sys.exit(f"don't know how to read {path}")


def partition(nets):
    """Drop single-pad nets (no connectivity) and return {frozenset(pads): name}."""
    return {frozenset(p): n for n, p in nets.items() if len(p) > 1}


def compare(ref_path, cand_path):
    rc, rn = load(ref_path)
    cc, cn = load(cand_path)
    ok = True

    missing = sorted(set(rc) - set(cc))
    extra = sorted(set(cc) - set(rc))
    if missing:
        ok = False
        print(f"components missing from candidate ({len(missing)}): {' '.join(missing)}")
    if extra:
        ok = False
        print(f"extra components in candidate ({len(extra)}): {' '.join(extra)}")
    for ref in sorted(set(rc) & set(cc)):
        a, b = rc[ref].get("lcsc", ""), cc[ref].get("lcsc", "")
        if a and b and a != b:
            ok = False
            print(f"  {ref}: LCSC {a} (ref) != {b} (candidate)")
        elif a and not b:
            print(f"  {ref}: candidate has no LCSC (ref {a})")

    rp, cp = partition(rn), partition(cn)
    # Only judge pads of components both sides have, so a missing part shows
    # up once above instead of as a cascade of net diffs.
    common = set(rc) & set(cc)
    def restrict(p):
        out = {}
        for pads, name in p.items():
            k = frozenset(x for x in pads if x[0] in common)
            if len(k) > 1:
                out[k] = name
        return out
    rp, cp = restrict(rp), restrict(cp)
    matched = set(rp) & set(cp)
    print(f"nets: {len(rp)} in reference, {len(cp)} in candidate, {len(matched)} identical")
    pad_to_cand = {pad: pads for pads in cp for pad in pads}
    for pads in sorted(set(rp) - matched, key=lambda s: rp[s]):
        ok = False
        print(f"\n  reference net {rp[pads]!r} ({len(pads)} pads) differs:")
        seen = set()
        for pad in sorted(pads):
            cand = pad_to_cand.get(pad)
            key = cand or frozenset()
            if key in seen:
                continue
            seen.add(key)
            if cand is None:
                print(f"    {pad[0]}.{pad[1]}: unconnected in candidate")
            else:
                name = cp[cand]
                lost = sorted(pads - cand)
                gained = sorted(cand - pads)
                print(f"    candidate net {name!r}: missing {fmt(lost)}; extra {fmt(gained)}")
    for pads in sorted(set(cp) - matched, key=lambda s: cp[s]):
        if not any(pad in {x for r in rp for x in r} for pad in pads):
            ok = False
            print(f"\n  candidate-only net {cp[pads]!r}: {fmt(sorted(pads))}")

    print("\nMATCH" if ok else "\nMISMATCH")
    return ok


def fmt(pads):
    return " ".join(f"{r}.{p}" for r, p in pads) or "-"


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]
    if cmd == "compare":
        return 0 if compare(*args[:2]) else 1
    comps, nets = load(args[0] if args else DEFAULT)
    if cmd == "json":
        print(json.dumps({"components": comps,
                          "nets": {n: sorted(p) for n, p in sorted(nets.items())}}, indent=1))
        return 0
    if cmd == "dump":
        print(f"{len(comps)} components:")
        for ref in sorted(comps, key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r) or 0))):
            c = comps[ref]
            print(f"  {ref:5} {c.get('lcsc',''):8} {c.get('footprint',''):40} {c.get('value','')[:24]:24} {c.get('atopile_address','')}")
        print(f"\n{len(nets)} nets:")
        for n in sorted(nets):
            print(f"  {n}: {fmt(sorted(nets[n]))}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
