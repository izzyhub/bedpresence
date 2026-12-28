# Runs inside route2.py (has b, pcbnew, MM, mm, V). Re-places every reference and adds labels.
H, TH = 0.8, 0.13
edge = b.GetBoardEdgesBoundingBox()
EL, ET, ER, EB = [pcbnew.ToMM(v) for v in (edge.GetLeft(), edge.GetTop(), edge.GetRight(), edge.GetBottom())]
def rect(bb, g=0.0):
    return (pcbnew.ToMM(bb.GetLeft()) - g, pcbnew.ToMM(bb.GetTop()) - g, pcbnew.ToMM(bb.GetRight()) + g, pcbnew.ToMM(bb.GetBottom()) + g)
def hit(a, c): return a[0] < c[2] and c[0] < a[2] and a[1] < c[3] and c[1] < a[3]
obst, body = [], {}
for f in b.GetFootprints():
    rs = []
    for p in f.Pads():
        rs.append(rect(p.GetBoundingBox(), 0.15))
    for g in f.GraphicalItems():
        if g.GetLayerName() == "F.Silkscreen": rs.append(rect(g.GetBoundingBox(), 0.12))
    obst += rs
    body[f.GetReference()] = (min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs))
for t in b.GetTracks():
    if t.Type() == pcbnew.PCB_VIA_T: obst.append(rect(t.GetBoundingBox(), 0.05))
# keep clear of the whole module and connector bodies
for ref in ("U7", "USB1", "P1", "P2", "P3", "P4", "SW1", "SW2"): obst.append(body[ref])
def ok(r):
    if r[0] < EL + 0.4 or r[1] < ET + 0.4 or r[2] > ER - 0.4 or r[3] > EB - 0.4: return False
    return not any(hit(r, o) for o in obst)
def cands(bd, w, h):
    cx, cy = (bd[0] + bd[2]) / 2, (bd[1] + bd[3]) / 2
    for gap in (0.2, 0.7, 1.3, 2.0, 3.0, 4.2):
        for ang, tw, th in ((0, w, h), (90, h, w)):
            yield (cx, bd[1] - gap - th / 2, ang); yield (cx, bd[3] + gap + th / 2, ang)
            yield (bd[2] + gap + tw / 2, cy, ang); yield (bd[0] - gap - tw / 2, cy, ang)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    yield (cx + sx * ((bd[2] - bd[0]) / 2 + gap + tw / 2), cy + sy * ((bd[3] - bd[1]) / 2 + gap + th / 2), ang)
def place(item, bd, name):
    item.SetTextSize(pcbnew.VECTOR2I(MM(H), MM(H))); item.SetTextThickness(MM(TH))
    item.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); item.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
    item.SetTextAngleDegrees(0); item.SetPosition(V(0, 0))
    r0 = rect(item.GetBoundingBox()); w, h = r0[2] - r0[0], r0[3] - r0[1]
    for x, y, ang in cands(bd, w, h):
        item.SetTextAngleDegrees(ang); item.SetPosition(V(x, y))
        r = rect(item.GetBoundingBox(), 0.1)
        if ok(r):
            obst.append(r); return
    print("NO SPOT", name)
def label(ref, text):
    t = pcbnew.PCB_TEXT(b); t.SetText(text); t.SetLayer(pcbnew.F_SilkS); b.Add(t)
    place(t, body[ref], text)
for ref, text in (("P1", "FSR1"), ("P2", "FSR2"), ("P3", "FSR3"), ("P4", "FSR4")): label(ref, text)
order = sorted(b.GetFootprints(), key=lambda f: ((body[f.GetReference()][2] - body[f.GetReference()][0]) * (body[f.GetReference()][3] - body[f.GetReference()][1]), f.GetReference()))
for f in order:
    place(f.Reference(), body[f.GetReference()], f.GetReference())
for ref, text in (("SW2", "BOOT"), ("SW1", "RESET"), ("D4", "STATUS")): label(ref, text)
