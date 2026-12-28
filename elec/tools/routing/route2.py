"""Place and route the board after the digital pots were removed.

Replays the layout work on the unrouted board from commit c8e73da: places the
twelve parked parts, removes the pot-era copper, routes every net, adds the
ground and thermal vias, then runs silkplace.py and refills the zones.

Run with KiCad 10's Python:

    git show c8e73da:zener/layout/Bedpresence/Bedpresence.kicad_pcb > unrouted.kicad_pcb
    "C:/Program Files/KiCad/10.0/bin/python.exe" route2.py unrouted.kicad_pcb routed.kicad_pcb

Coordinates are absolute, so it only applies to that board. Check the result
with elec/tools/verify.py before using it.
"""
import os, pcbnew, sys
src, dst = sys.argv[1], sys.argv[2]
b = pcbnew.LoadBoard(src)
MM = pcbnew.FromMM
V = lambda x, y: pcbnew.VECTOR2I(MM(x), MM(y))
mm = lambda v: round(pcbnew.ToMM(v), 3)
F, B = pcbnew.F_Cu, pcbnew.B_Cu

# ---- 1. placement -------------------------------------------------------
PLACE = {
    # LDO cluster above the USB connector
    "U5": (153.0, 80.0, 0), "C2": (155.5, 79.35, 0), "C15": (151.97, 77.75, 90),
    "R12": (148.9, 79.57, -90), "R13": (148.9, 81.8, -90),
    # USB ESD clamp in line with the data pair
    "D3": (141.25, 80.0, 180),
    # FSR1/2 clamp + pull-ups
    "D1": (131.0, 37.0, -90), "R8": (133.8, 36.57, 90), "R9": (135.3, 37.43, -90),
    # FSR3/4 clamp + pull-ups
    "D2": (131.5, 70.0, 90), "R11": (128.7, 69.57, 90), "R10": (127.2, 70.43, -90),
    # boot button + pull-up, status LED
    "SW2": (143.5, 43.0, 0), "R14": (147.3, 41.93, 180),
    "R15": (140.5, 50.08, 0), "D4": (143.0, 50.08, 180),
}
for ref, (x, y, a) in PLACE.items():
    f = b.FindFootprintByReference(ref)
    f.SetOrientationDegrees(a); f.SetPosition(V(x, y))

pads = {}
for f in b.GetFootprints():
    for p in f.Pads():
        pads.setdefault(f"{f.GetReference()}.{p.GetNumber()}", p)
def P(name):
    p = pads[name].GetPosition(); return (mm(p.x), mm(p.y))
def N(name): return pads[name].GetNetname()

# ---- 2. rip up pot-era copper ------------------------------------------
def junk(t):
    n = t.GetNetname()
    if t.Type() == pcbnew.PCB_VIA_T:
        x, y = mm(t.GetPosition().x), mm(t.GetPosition().y)
        if n.endswith("_SENSE") or n == "V3V3": return True
        if n.startswith("USB_D_"): return y < 84.5
        if n == "GND": return (x, y) == (132.5, 37.44)
        return False
    s, e = t.GetStart(), t.GetEnd()
    xs, ys = (mm(s.x), mm(e.x)), (mm(s.y), mm(e.y))
    if n.endswith("_SENSE"): return True
    if n.startswith("USB_D_"): return min(ys) < 84.5
    if n == "V3V3": return not (max(xs) < 127.1 and min(ys) > 60)
    if n == "VBUS": return max(xs) > 154.5 or min(ys) < 81
    if n == "GND": return min(ys) < 38.5 or (max(xs) > 147 and min(ys) < 84)
    return False
dead = [t for t in b.GetTracks() if junk(t)]
for t in dead: b.Remove(t)
print("removed", len(dead))

# ---- 3. routing ----------------------------------------------------------
def seg(net, layer, w, *pts):
    pts = [P(p) if isinstance(p, str) else p for p in pts]
    for a, c in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(b); t.SetStart(V(*a)); t.SetEnd(V(*c)); t.SetWidth(MM(w))
        t.SetLayer(layer); t.SetNet(b.FindNet(net)); b.Add(t)
def via(net, x, y, d=0.6, drill=0.3):
    v = pcbnew.PCB_VIA(b); v.SetPosition(V(x, y)); v.SetViaType(pcbnew.VIATYPE_THROUGH)
    v.SetLayerPair(F, B); v.SetWidth(F, MM(d)); v.SetDrill(MM(drill)); v.SetNet(b.FindNet(net)); b.Add(v)
def X(p): return P(p)[0]
def Y(p): return P(p)[1]

for k, n in {"D1.1":"FSR1_SENSE","D1.3":"FSR2_SENSE","D1.5":"V3V3","D2.4":"FSR4_SENSE","D2.6":"FSR3_SENSE",
             "D3.3":"USB_D_N","D3.6":"USB_D_P","R8.2":"FSR1_SENSE","R11.2":"FSR4_SENSE","U5.1":"V3V3"}.items():
    assert N(k) == n, (k, N(k))
for k in ["D1.1","D1.2","D1.3","D1.4","D1.5","D1.6","D2.1","D2.2","D2.3","D2.4","D2.5","D2.6","D3.1","D3.2","D3.3","D3.4","D3.5","D3.6",
          "R8.1","R8.2","R9.1","R9.2","R10.1","R10.2","R11.1","R11.2","R12.1","R12.2","R13.1","R13.2","R14.1","R14.2","R15.1","R15.2",
          "C2.1","C2.2","C15.1","C15.2","D4.1","D4.2","SW2.1","SW2.2","SW2.3","SW2.4","U5.1","U5.2","U5.3","U5.4","U5.6","U5.7"]:
    print(k, N(k), P(k))

# -- FSR1 / FSR2 (top) --
seg("FSR1_SENSE", F, 0.2, "P1.1", (139.5, 30.35), (133.8, Y("D1.6")), "D1.6")
seg("FSR1_SENSE", F, 0.2, "D1.6", "D1.1")
seg("FSR1_SENSE", F, 0.2, "D1.1", (123.0, Y("D1.1")), (119.5, Y("D1.1") + 3.5), "R4.1")
seg("FSR2_SENSE", B, 0.2, "P2.1", (173.5 - 14.95, 37.95), (136.6, 37.95))
via("FSR2_SENSE", 136.6, 37.95)
seg("FSR2_SENSE", F, 0.2, (136.6, 37.95), "D1.4")
seg("FSR2_SENSE", F, 0.2, "D1.4", "D1.3")
seg("FSR2_SENSE", F, 0.2, "D1.3", (124.55, 37.95), "R5.1")
seg("GND", F, 0.25, "D1.2", (128.6, 37.0)); via("GND", 128.6, 37.0)
# V3V3 to the clamp and pull-ups, spur up the east side from the trunk
seg("V3V3", F, 0.3, "D1.5", "R8.1", "R9.1", (147.73, 37.0), "R14.1", (147.73, 74.0))

# -- FSR3 / FSR4 (bottom) --
seg("FSR4_SENSE", B, 0.2, "P4.1", (159.0, 82.0), (159.0, 78.7), (155.6, 75.3), (136.4, 75.3), (134.9, 73.8), (134.9, 69.05))
via("FSR4_SENSE", 134.9, 69.05)
seg("FSR4_SENSE", F, 0.2, (134.9, 69.05), "D2.3")
seg("FSR4_SENSE", F, 0.2, "D2.3", "D2.4")
seg("FSR4_SENSE", F, 0.2, "D2.4", (127.66, 69.05), "R7.1")
seg("FSR3_SENSE", B, 0.2, "P3.1", (132.0, 72.6)); via("FSR3_SENSE", 132.0, 72.6)
seg("FSR3_SENSE", F, 0.2, (132.0, 72.6), (132.65, 71.95), "D2.1")
seg("FSR3_SENSE", F, 0.2, "D2.1", "D2.6")
seg("FSR3_SENSE", F, 0.2, "D2.6", (126.0, 70.95), (124.5, 69.45), "R6.1")
seg("GND", F, 0.25, "D2.2", (134.0, 70.0)); via("GND", 134.0, 70.0)
seg("V3V3", F, 0.3, "D2.5", "R11.1", "R10.1", (126.2, 70.0)); via("V3V3", 126.2, 70.0)
seg("V3V3", B, 0.3, (126.2, 70.0), (126.2, 73.0), (127.2, 74.0)); via("V3V3", 127.2, 74.0)

# -- V3V3 trunk: LDO -> ESP32, hopping under the USB pair --
seg("V3V3", F, 0.3, "U5.1", "C15.1")
seg("V3V3", F, 0.5, "C15.1", (150.9, Y("C15.1")), (150.9, 74.5), (150.4, 74.0), (143.6, 74.0))
via("V3V3", 143.6, 74.0, 0.8, 0.4); via("V3V3", 139.0, 74.0, 0.8, 0.4)
seg("V3V3", B, 0.5, (143.6, 74.0), (139.0, 74.0))
seg("V3V3", F, 0.5, (139.0, 74.0), (127.035, 74.0))
seg("V3V3", F, 0.25, (150.9, Y("C15.1")), (149.87, Y("C15.1")), "R12.1")

# -- LDO --
seg("LDO.FB", F, 0.2, "U5.2", "R12.2", "R13.1")
seg("VBUS", F, 0.5, (153.5, 84.31), (155.08, 84.31), "C2.1")
seg("VBUS", F, 0.3, "C2.1", "U5.6")
seg("VBUS", F, 0.3, (155.08, Y("U5.4")), "U5.4")
seg("GND", F, 0.3, "U5.3", (153.0, Y("U5.3")))
seg("GND", F, 0.5, (153.0, 82.0), (153.0, 76.5))
via("GND", 153.0, 82.0, 0.8, 0.4); via("GND", 153.0, 76.5, 0.8, 0.4)
seg("GND", F, 0.3, "C15.2", (153.0, Y("C15.2")))
seg("GND", F, 0.3, "C2.2", (156.9, 79.35)); via("GND", 156.9, 79.35)
seg("GND", F, 0.25, "R13.2", (148.9, 83.0)); via("GND", 148.9, 83.0)

# -- USB pair through D3 --
seg("USB_D_N", F, 0.2, (146.0, 89.0), (X("D3.4"), 89.0 - (146.0 - X("D3.4"))), "D3.4", "D3.3",
    (X("D3.3"), X("D3.3") - 67.5), (135.24, 67.74), "U7.13")
seg("USB_D_P", F, 0.2, (143.5, 85.31), (X("D3.6"), 85.31 - (143.5 - X("D3.6"))), "D3.6", "D3.1",
    (X("D3.1"), X("D3.1") - 68.5), (136.51, 68.01), "U7.14")
seg("GND", F, 0.25, "D3.2", (X("D3.2"), 77.6)); via("GND", X("D3.2"), 77.6)
seg("VBUS", F, 0.3, "D3.5", (X("D3.5"), 82.5)); via("VBUS", X("D3.5"), 82.5)
seg("VBUS", B, 0.3, (X("D3.5"), 82.5), (X("D3.5") + 1.0, 83.5), (145.3, 83.5)); via("VBUS", 145.3, 83.5)
seg("VBUS", F, 0.3, (145.3, 83.5), "C1.1")

# -- boot button, status LED --
seg("MCU.BOOT", F, 0.2, "U7.27", (136.51, 43.0), (137.58, 41.93), "SW2.1", "SW2.2", "R14.2")
seg("STATUS_LED", F, 0.2, "U7.23", "R15.1")
seg("LED_A", F, 0.2, "R15.2", "D4.2")
seg("GND", F, 0.25, "D4.1", (145.2, 50.08)); via("GND", 145.2, 50.08)


# -- ground stitching around the single back-layer crossing under the USB pair --
for x, y in [(138.0, 72.9), (144.7, 73.0), (138.4, 76.5), (144.4, 76.5), (141.25, 76.35)]:
    via("GND", x, y)
seg("GND", F, 0.25, (X("D3.2"), 77.6), (141.25, 76.35))

# -- ESP32 exposed pad: vias in the gaps of the 3x3 land array --
seg("GND", F, 0.3, (126.32, 53.35), (129.12, 56.15))
seg("GND", F, 0.3, (126.32, 56.15), (129.12, 53.35))
for x, y in [(127.02, 54.05), (128.42, 54.05), (127.02, 55.45), (128.42, 55.45)]:
    via("GND", x, y, 0.5, 0.3)

# -- LDO thermal: vias in the exposed pad and a bar of vias at each end --
for y in (79.55, 80.45): via("GND", 153.0, y, 0.5, 0.3)
for y in (76.5, 82.0):
    seg("GND", F, 0.5, (152.0, y), (154.0, y))
    via("GND", 152.0, y); via("GND", 154.0, y)

silk = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "silkplace.py")
exec(open(silk, encoding="utf-8").read())
print("filling", flush=True)
filler = pcbnew.ZONE_FILLER(b); filler.Fill(b.Zones())
pcbnew.SaveBoard(dst, b)
print("saved")
