"""Board-specific acceptance criteria, independent of compiler net names."""

import re
from collections import Counter

from footprints import location, number, pattern
from netlist import child, children, pcb_data, properties


def connections():
    """Expected multi-pin nets. Physical pin numbers, including the WROOM module."""
    nets = {
        "GND": "U7.1 U7.40 U7.41 U5.3 U5.7 USB1.1 USB1.2 USB1.3 USB1.4 "
        "USB1.A1 USB1.A12 USB1.B1 USB1.B12 R2.2 R3.2 R13.2 SW1.3 SW1.4 SW2.3 SW2.4",
        # U5.4 is the LDO's enable, tied to its input. U5.5 must stay open.
        "VBUS": "USB1.A4 USB1.A9 USB1.B4 USB1.B9 U5.4 U5.6 C1.1 C2.1 D3.5",
        "3V3": "U5.1 U7.2 R1.1 R12.1 R14.1 C3.1 C4.1 C5.1 C15.1 D1.5 D2.5",
        "Feedback": "U5.2 R12.2 R13.1",
        "CC1": "USB1.A5 R2.1",
        "CC2": "USB1.B5 R3.1",
        "D+": "USB1.A6 USB1.B6 U7.14 D3.1 D3.6",
        "D-": "USB1.A7 USB1.B7 U7.13 D3.3 D3.4",
        "EN": "U7.3 R1.2 SW1.1 SW1.2 C14.1",
        "Boot": "U7.27 R14.2 SW2.1 SW2.2",
        "SCK": "U7.20",
        "MOSI": "U7.21",
    }
    for c in range(1, 16):
        nets["GND"] += f" C{c}.2"
    for d in range(1, 4):
        nets["GND"] += f" D{d}.2"
    clamps = ["D1.1 D1.6", "D1.3 D1.4", "D2.1 D2.6", "D2.3 D2.4"]
    for n, (cs, adc) in enumerate([(19, 39), (8, 38), (9, 4), (10, 5)], 1):
        nets["GND"] += f" U{n}.4 P{n}.2 H{n}.1"
        nets["3V3"] += f" U{n}.8 C{5 + n}.1 R{7 + n}.1"
        nets["SCK"] += f" U{n}.2"
        nets["MOSI"] += f" U{n}.3"
        nets[f"CS{n}"] = f"U{n}.1 U7.{cs}"
        nets[f"Limit{n}"] = f"U{n}.5 R{7 + n}.2"
        nets[f"Sense{n}"] = f"U{n}.6 U{n}.7 P{n}.1 R{3 + n}.1 {clamps[n - 1]}"
        nets[f"ADC{n}"] = f"R{3 + n}.2 C{9 + n}.1 U7.{adc}"
    return {name: frozenset(pins.split()) for name, pins in nets.items()}


def check_nets(nets):
    actual = {
        frozenset(f"{r}.{p}" for r, p in pins)
        for pins in nets.values()
        if len(pins) > 1
    }
    for name, expected in connections().items():
        if expected not in actual:
            found = max(actual, key=lambda pins: len(pins & expected), default=set())
            raise ValueError(
                f"{name}: missing {sorted(expected - found)}, extra {sorted(found - expected)}"
            )
        actual.remove(expected)
    if actual:
        raise ValueError(f"unexpected connections: {actual}")


def check_outline(tree, module):
    # Coordinates relative to the module, so the page origin can move.
    x, y, angle = location(module)
    if angle != 90:
        raise ValueError("unexpected antenna orientation")

    def point(node):
        return (round(number(node[1]) - x, 5), round(number(node[2]) - y, 5))

    def rectangle(left, top, right, bottom):
        return [(left, top), (right, top), (right, bottom), (left, bottom)]

    def sides(points):
        return {frozenset(pair) for pair in zip(points, points[1:] + points[:1])}

    edges = set()
    for item in tree[1:]:
        if not item[0].startswith("gr_") or child(item, "layer")[1] != "Edge.Cuts":
            continue
        if item[0] not in ("gr_line", "gr_rect"):
            raise ValueError("unexpected edge shape")
        a, b = [point(child(item, key)) for key in ("start", "end")]
        edges.update(
            sides(rectangle(*a, *b)) if item[0] == "gr_rect" else [frozenset((a, b))]
        )
    if edges != sides(rectangle(-10.39, -35.25, 61.11, 40.25)):
        raise ValueError("outline or antenna overhang changed")
    for zone in children(tree, "zone"):
        rules = child(zone, "keepout")
        if not rules or set((child(zone, "layers") or [])[1:]) != {"F.Cu", "B.Cu"}:
            continue
        if any(
            child(rules, k) != [k, "not_allowed"]
            for k in ("tracks", "vias", "pads", "copperpour", "footprints")
        ):
            continue
        points = children(child(child(zone, "polygon"), "pts"), "xy")
        if sides(list(map(point, points))) == sides(
            rectangle(-10.39, -9.25, -9.39, 9.25)
        ):
            return
    raise ValueError("missing two-layer antenna keepout")


def check_board(tree, parts, assembly, patterns):
    components, nets = pcb_data(tree)
    if components.keys() != assembly.keys():
        raise ValueError(
            f"unexpected or missing references: {components.keys() ^ assembly.keys()}"
        )
    check_nets(nets)
    fps = {properties(fp)["reference"]: fp for fp in children(tree, "footprint")}
    check_outline(tree, fps["U7"])
    for ref, mpn in assembly.items():
        fp, part, found = fps[ref], parts[mpn], components[ref]
        if child(fp, "layer")[1] != "F.Cu":
            raise ValueError(f"{ref}: unexpected board side")
        if not part.get("footprint_only") and not re.fullmatch(
            r"C[0-9]+", part["lcsc"]
        ):
            raise ValueError(f"{ref}: missing catalog supplier ID")
        if part["value"]:

            def nominal(value):
                return (
                    value.split()[0].replace("µ", "u").removesuffix("Ω")
                    if value.strip()
                    else ""
                )

            if nominal(found["value"]) != nominal(part["value"]):
                raise ValueError(
                    f"{ref}: expected {part['value']}, found {found['value']}"
                )
        if found["lcsc"] != part["lcsc"] or (
            part["lcsc"] and found["mpn"] and found["mpn"] != mpn
        ):
            raise ValueError(f"{ref}: expected {mpn} / {part['lcsc']}, found {found}")
        if part["lcsc"] and set(child(fp, "attr") or []) & {
            "dnp",
            "exclude_from_bom",
            "exclude_from_pos_files",
        }:
            raise ValueError(f"{ref}: assembly exclusion")
        expected = Counter(map(tuple, patterns[part["footprint"]]))
        actual = pattern(fp)
        if actual != expected:
            raise ValueError(
                f"{ref}: missing {expected - actual}, extra {actual - expected}"
            )
    return fps


def check_drc(report):
    # One exception per existing USB1 contact. Never allow a smaller gap.
    remaining = {"A4": 0.2225, "A9": 0.2225, "B1": 0.1901, "B12": 0.1901}
    errors = list(report["unconnected_items"])
    for v in report["violations"]:
        if v["severity"] != "error":
            continue
        # Match on what matters, not KiCad's exact wording: a USB1 NPTH and a
        # named USB1 pad, and the measured gap in mm.
        descriptions = [i["description"] for i in v["items"]]
        holes = [d for d in descriptions if re.match(r"NPTH\b.*\bof USB1\b", d)]
        pads = [
            m[1] for d in descriptions if (m := re.match(r"Pad (\w+)\b.*\bof USB1\b", d))
        ]
        if v["type"] == "hole_clearance" and len(descriptions) == 2 and holes and pads:
            pad = pads
            gap = re.search(r"actual\D*?([\d.]+)\s*mm", v["description"])
            if gap and float(gap[1]) >= remaining.get(pad[0], float("inf")):
                del remaining[pad[0]]
                continue
        errors.append(v)
    if errors:
        raise ValueError(f"unexpected DRC findings: {errors}")
    print(f"DRC: {4 - len(remaining)} known USB1 hole clearances, zero other errors")
