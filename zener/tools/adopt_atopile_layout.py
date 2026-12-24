"""One-off migration: carry the atopile board's placement and routing over to
the Zener layout.

Zener's layout sync matches board footprints to components by their `Path`
property and KIID path (uuid5 of the instance path). atopile boards have
neither, so this copies the reference board and gives each footprint the Path
and KIID path of the Zener component with the same reference designator.
A following `pcb layout` then swaps in the Zener library footprints in place
and renames the nets, keeping positions, tracks, vias and zones.

usage: adopt_atopile_layout.py <atopile.kicad_pcb> <fresh-zener.kicad_pcb> <out.kicad_pcb>
"""
import re, sys, uuid

ref_path, gen_path, out_path = sys.argv[1:]

def paths_by_refdes(text):
    out = {}
    for m in re.finditer(r'\(property "Reference" "([^"]+)".*?\(property "Path" "([^"]+)"', text, re.S):
        out[m.group(1)] = m.group(2)
    return out

gen = paths_by_refdes(open(gen_path).read())
src = open(ref_path).read()

# Split the board into footprint blocks by scanning parens.
out, i, n = [], 0, 0
while True:
    j = src.find("\n\t(footprint ", i)
    if j < 0:
        out.append(src[i:]); break
    out.append(src[i:j + 1])
    depth, k = 0, j + 1
    while True:
        c = src[k]
        if c == '"':
            k = src.index('"', k + 1)
            while src[k - 1] == "\\": k = src.index('"', k + 1)
        elif c == "(": depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0: break
        k += 1
    fp = src[j + 1:k + 1]
    refm = re.search(r'\(property "Reference" "([^"]+)"', fp)
    zpath = gen.get(refm.group(1)) if refm else None
    if zpath:
        u = str(uuid.uuid5(uuid.NAMESPACE_URL, zpath))
        kiid = f'\n\t\t(path "/{u}/{u}")'
        if '\n\t\t(path ' in fp:
            fp = re.sub(r'\n\t\t\(path "[^"]*"\)', kiid, fp, count=1)
        else:  # atopile boards have no schematic, so no KIID paths
            at = re.search(r'\n\t\t\((attr|fp_|pad|model|embedded)', fp)
            fp = fp[:at.start()] + kiid + fp[at.start():]
        fp = re.sub(r'(\(property "Reference" "[^"]+"(?:.|\n)*?\n\t\t\))',
                    lambda m: m.group(1) + f'\n\t\t(property "Path" "{zpath}"\n\t\t\t(at 0 0 0)\n\t\t\t(layer "F.Fab")\n\t\t\t(hide yes)\n\t\t\t(uuid "{uuid.uuid4()}")\n\t\t\t(effects (font (size 1 1)))\n\t\t)', fp, count=1)
        n += 1
    out.append(fp)
    i = k + 1
open(out_path, "w").write("".join(out))
print(f"re-keyed {n} footprints", file=sys.stderr)
