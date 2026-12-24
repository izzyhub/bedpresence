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
              (Use "json" to export all component metadata including pad_counts.)

Usage:
  python elec/tools/netlist.py dump [board]            # human-readable dump
  python elec/tools/netlist.py json [board]            # the .json form above
  python elec/tools/netlist.py compare [--strict-singletons] <ref> <candidate>   # exit 1 on mismatch
PCB comparisons also verify physical pad counts (including unnumbered holes)
and reject partially wired duplicate numbers. A labelled single pin and a bare
pin are equivalent unless --strict-singletons is given. JSON from this tool
retains pad counts. A schematic .net cannot describe physical multiplicity.
Default board: elec/layout/default/default.kicad_pcb
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

DEFAULT = "elec/layout/default/default.kicad_pcb"
TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+')


def parse_sexpr(text):
    stack, cur = [], []
    for tok in TOKEN.findall(text):
        if tok == "(":
            stack.append(cur)
            cur = []
        elif tok == ")":
            if not stack:
                raise ValueError("unexpected closing parenthesis")
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(tok[1:-1].replace('\\"', '"') if tok.startswith('"') else tok)
    if stack or len(cur) != 1:
        raise ValueError("expected a single balanced KiCad document")
    return cur[0]


def children(node, head):
    return [c for c in node if isinstance(c, list) and c and c[0] == head]


def child(node, head):
    found = children(node, head)
    return found[0] if found else None


def properties(fp):
    return {p[1].lower(): p[2] for p in children(fp, "property") if len(p) >= 3}


def load_kicad_pcb(path):
    return pcb_data(parse_sexpr(Path(path).read_text(encoding="utf-8")))


def pcb_data(tree):
    # KiCad <=8 numbers nets in a table; atopile/KiCad 9+ store names on pads.
    netnames = {n[1]: n[2] for n in children(tree, "net") if len(n) >= 3}
    comps, nets = {}, defaultdict(set)
    for fp in children(tree, "footprint"):
        props = properties(fp)
        ref = props.get("reference")
        if not ref or ref in comps:
            raise ValueError(f"missing or duplicate footprint reference: {ref}")
        pads = children(fp, "pad")
        # tscircuit emits standalone paste apertures. Count copper and holes
        # here, and compare the individual mask/paste apertures in the fab check.
        physical = [p for p in pads if child(p, "drill") or
                    any(layer.endswith(".Cu") for layer in child(p, "layers")[1:])]
        comps[ref] = {
            "footprint": fp[1].split(":")[-1],
            "lcsc": props.get("lcsc") or props.get("supplier part number", ""),
            "mpn": props.get("mpn") or props.get("partnumber", ""),
            "value": props.get("value", ""),
            "atopile_address": props.get("atopile_address", ""),
            "pad_counts": dict(Counter(p[1] for p in physical)),
        }
        assigned = {}
        for pad in physical:
            net = child(pad, "net") or ["net", ""]
            name = net[-1] if len(net) >= 3 else netnames.get(net[1], net[1])
            if name == "0" and net[1] == "0":
                name = ""
            pin = pad[1]
            if not pin:
                if name:
                    raise ValueError(f"{ref}: unnumbered pad on {name}")
                continue
            if assigned.setdefault(pin, name) != name:
                raise ValueError(f"{ref}.{pin}: inconsistent nets across physical pads")
            if name:
                nets[name].add((ref, pin))
    return comps, nets


def load_kicad_net(path):
    tree = parse_sexpr(Path(path).read_text(encoding="utf-8"))
    comps, nets = {}, defaultdict(set)
    for comp in children(child(tree, "components") or [], "comp"):
        ref = child(comp, "ref")[1]
        if ref in comps:
            raise ValueError(f"duplicate schematic reference: {ref}")
        fields = {f[1][1].lower(): f[2] for f in children(child(comp, "fields") or [], "field")
                  if len(f) >= 3 and isinstance(f[1], list)}
        fpn = child(comp, "footprint")
        comps[ref] = {
            "footprint": fpn[1].split(":")[-1] if fpn else "",
            "lcsc": fields.get("lcsc") or fields.get("supplier part number", ""),
            "value": (child(comp, "value") or ["", ""])[1],
        }
    for net in children(child(tree, "nets") or [], "net"):
        name = child(net, "name")[1]
        nodes = {(child(n, "ref")[1], str(child(n, "pin")[1])) for n in children(net, "node")}
        nets[name] |= nodes
    return comps, nets


def load_json(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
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


def partition(nets, strict=False):
    """Optionally include single-pad nets. Return {frozenset(pads): name}."""
    return {frozenset(p): n for n, p in nets.items() if strict or len(p) > 1}


def compare(ref_path, cand_path, strict=False):
    ref_path, cand_path = str(ref_path), str(cand_path)
    rc, rn = load(ref_path)
    cc, cn = load(cand_path)
    for comps, nets in [(rc, rn), (cc, cn)]:
        if not comps:
            raise ValueError("missing component inventory")
        seen = set()
        for name, pads in nets.items():
            for pad in pads:
                if pad[0] not in comps or pad in seen:
                    raise ValueError(f"{name}: unknown reference or multiply assigned pin {pad}")
                seen.add(pad)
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
            ok = False
            print(f"  {ref}: candidate has no LCSC (ref {a})")

        for key in ("pad_counts", "mpn"):
            a, b = rc[ref].get(key), cc[ref].get(key)
            # TS exports supplier IDs without MPNs. Schematic netlists
            # have one logical pin regardless of the number of copper pads.
            comparable = bool(b) if key == "mpn" else not cand_path.endswith(".net")
            if a and comparable and b != a:
                ok = False
                print(f"  {ref}: {key} {a} (ref) != {b} (candidate)")

    rp, cp = partition(rn, strict), partition(cn, strict)
    # Only judge pads of components both sides have, so a missing part shows
    # up once above instead of as a cascade of net diffs.
    common = set(rc) & set(cc)
    def restrict(p):
        out = {}
        for pads, name in p.items():
            k = frozenset(x for x in pads if x[0] in common)
            if len(k) > 1 or (strict and k):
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
        strict = "--strict-singletons" in args
        if strict:
            args.remove("--strict-singletons")
        if len(args) != 2:
            sys.exit("compare expects a reference and candidate")
        try:
            return 0 if compare(*args, strict=strict) else 1
        except ValueError as error:
            sys.exit(str(error))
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
