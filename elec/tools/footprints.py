"""Normalize KiCad land patterns independently of board position and net names."""

from collections import Counter

from netlist import child, children


def number(value):
    return round(float(value), 6)


def location(node):
    at = child(node, "at")
    return number(at[1]), number(at[2]), number(at[3]) % 360 if len(at) > 3 else 0


def absolute(fp, pad):
    """Board position of a pad. KiCad rotates footprints clockwise in Y-down
    coordinates; pad angles in the file already include the footprint's."""
    import math

    x, y, angle = location(fp)
    dx, dy, _ = location(pad)
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return x + dx * c + dy * s, y - dx * s + dy * c


def pattern(fp):
    """Multiset of layer-specific apertures in the footprint's local frame."""
    result = Counter()
    rotation = location(fp)[2]
    for pad in children(fp, "pad"):
        x, y, angle = location(pad)
        angle = (angle - rotation) % 180
        w, h = map(number, child(pad, "size")[1:])
        shape = pad[3]
        ratio = number((child(pad, "roundrect_rratio") or [None, 0])[1])
        if shape == "roundrect" and ratio == 0.5:
            shape, ratio = "oval", 0
        if shape not in ("circle", "oval", "rect", "roundrect"):
            raise ValueError(f"unsupported pad shape {shape}")
        drill = child(pad, "drill")
        if drill:
            dims = [number(d) for d in drill[1:] if isinstance(d, str) and d != "oval"]
            offset = child(drill, "offset")
            if offset and any(map(number, offset[1:])):
                raise ValueError("offset drill requires explicit verification")
            dw, dh = dims[0], dims[-1]
            if angle == 90:
                dw, dh = dh, dw
            result[
                "drill", pad[1], pad[2], x, y, dw, dh, angle % 90 if dw != dh else 0
            ] += 1
        if angle == 90:
            w, h, angle = h, w, 0
        if w == h:
            angle = 0 if shape == "circle" else angle % 90
        for layer in child(pad, "layers")[1:]:
            copper = layer.endswith(".Cu")
            result[
                layer,
                pad[1] if copper else "",
                pad[2] if copper else "",
                x,
                y,
                w,
                h,
                angle,
                shape,
                ratio,
            ] += 1
        for key in (
            "solder_mask_margin",
            "solder_paste_margin",
            "solder_paste_margin_ratio",
        ):
            if child(pad, key):
                result[key, x, y, number(child(pad, key)[1])] += 1
    for key in ("solder_mask_margin", "solder_paste_margin", "solder_paste_ratio"):
        if child(fp, key):
            result[key, number(child(fp, key)[1])] += 1
    return result


def snapshot(tree):
    """Export a candidate catalog for review from a named KiCad library layout."""
    import json

    patterns = {}
    for fp in children(tree, "footprint"):
        name = fp[1].split(":")[-1]
        pads = sorted(pattern(fp).elements())
        if patterns.setdefault(name, pads) != pads:
            raise ValueError(f"multiple land patterns named {name}")
    # One aperture per line keeps geometric diffs small.
    print("{")
    entries = []
    for name, pads in sorted(patterns.items()):
        lines = ",\n".join("    " + json.dumps(pad) for pad in pads)
        entries.append(f"  {json.dumps(name)}: [\n{lines}\n  ]")
    print(",\n".join(entries))
    print("}")


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    from netlist import parse_sexpr

    parser = argparse.ArgumentParser(description=snapshot.__doc__)
    parser.add_argument("board", type=Path)
    snapshot(parse_sexpr(parser.parse_args().board.read_text()))
