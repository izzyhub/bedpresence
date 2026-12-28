"""Check a KiCad PCB against the vendored catalog and export review artifacts.

The output readers compare geometry, not text: Gerber and Excellon units and
precision come from the file headers, positions match within TOLERANCE, and
the expected apertures are derived from the board's own pads. A KiCad upgrade
that changes formatting should pass; one that changes what is manufactured
should not. Anything the readers cannot interpret fails with a message naming
the construct, so extend them rather than loosening a comparison.
"""

import argparse
import csv
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

from bedpresence import check_board, check_drc
from footprints import absolute, location, number
from netlist import child, children, compare, parse_sexpr, properties

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT.parent / "zener/layout/Bedpresence/Bedpresence.kicad_pcb"
# Millimetres. KiCad writes Gerbers at 1 nm and drills at 1 um resolution.
TOLERANCE = 0.002


def unmatched(expected, actual, tolerance=TOLERANCE):
    """Pair two lists of numeric tuples within tolerance. Return the leftovers."""
    actual = list(actual)
    missing = []
    for item in expected:
        for i, other in enumerate(actual):
            if len(other) == len(item) and all(
                abs(a - b) <= tolerance for a, b in zip(item, other)
            ):
                del actual[i]
                break
        else:
            missing.append(item)
    return missing, actual


def read_gerber(path):
    """Flashes of an RS-274X file as (component, x, y, aperture) in mm.

    Coordinates are KiCad's: Y up, so the negation of the board's Y.
    The aperture is (template, [parameters in mm]).
    """
    text = path.read_text()
    fs = re.search(r"%FSLAX(\d)(\d)Y(\d)(\d)\*%", text)
    mo = re.search(r"%MO(MM|IN)\*%", text)
    if not fs or not mo or fs[2] != fs[4]:
        raise ValueError(f"{path}: unsupported coordinate format")
    unit = 25.4 if mo[1] == "IN" else 1.0
    scale = unit / 10 ** int(fs[2])
    apertures, flashes = {}, []
    ref = aperture = None
    x = y = 0
    for line in text.splitlines():
        if match := re.fullmatch(r"%TO\.C,([^,*]+)[^*]*\*%", line):
            ref = match[1]
        elif re.fullmatch(r"%TD(\.C)?\*%", line):
            ref = None
        elif match := re.fullmatch(r"%ADD(\d+)([A-Za-z_$][\w.$]*)(?:,([^*]*))?\*%", line):
            params = [float(v) * unit for v in match[3].split("X")] if match[3] else []
            apertures[match[1]] = (match[2], params)
        elif match := re.fullmatch(r"(?:G54)?D(\d+)\*", line):
            if int(match[1]) < 10:
                raise ValueError(f"{path}: unsupported operation {line}")
            aperture = match[1]
        elif match := re.fullmatch(
            r"(?:G0?[123])?(?:X(-?\d+))?(?:Y(-?\d+))?(?:I-?\d+)?(?:J-?\d+)?D0?([123])\*",
            line,
        ):
            x = int(match[1]) if match[1] else x
            y = int(match[2]) if match[2] else y
            if match[3] == "3":
                flashes.append((ref, x * scale, y * scale, apertures[aperture]))
    if not text.rstrip().endswith("M02*"):
        raise ValueError(f"{path}: incomplete Gerber")
    return flashes


def aperture_size(path, aperture):
    template, params = aperture
    if template in ("R", "O") and len(params) >= 2:
        return params[0], params[1]
    if template == "C" and params:
        return params[0], params[0]
    if template == "RoundRect" and len(params) >= 9:
        # KiCad's macro for rounded pads: corner radius, then the four corner
        # centres. The outline extends one radius beyond them.
        radius, xs, ys = params[0], params[1:9:2], params[2:9:2]
        return max(xs) - min(xs) + 2 * radius, max(ys) - min(ys) + 2 * radius
    raise ValueError(
        f"{path}: aperture {template} is not supported by verify.py; extend aperture_size"
    )


def margin(tree, fp, pad, layer, w, h):
    """KiCad's per-side (x, y) mask or paste expansion: pad, then footprint, then board."""

    def setting(*keys):
        for node in (pad, fp, child(tree, "setup") or []):
            for key in keys:
                if found := child(node, key):
                    return number(found[1])
        return 0.0

    if layer == "Mask":
        grow = setting("solder_mask_margin", "pad_to_mask_clearance")
        return grow, grow
    grow = setting("solder_paste_margin", "pad_to_paste_clearance")
    ratio = setting(
        "solder_paste_margin_ratio", "solder_paste_ratio", "pad_to_paste_clearance_ratio"
    )
    return grow + ratio * w, grow + ratio * h


def check_flashes(path, tree):
    """Each pad on this layer is flashed once at its size, and nothing else is."""
    layer = "Mask" if "Mask" in path.name else "Paste"
    side = "B" if "B_" in path.name else "F"
    expected = {}
    for fp in children(tree, "footprint"):
        ref = properties(fp)["reference"]
        for pad in children(fp, "pad"):
            layers = child(pad, "layers")[1:]
            if f"{side}.{layer}" not in layers and f"*.{layer}" not in layers:
                continue
            w, h = map(number, child(pad, "size")[1:])
            angle = location(pad)[2]
            if not math.isclose(angle / 90, round(angle / 90), abs_tol=1e-6):
                raise ValueError(f"{ref}: pad {pad[1]} at {angle} degrees is not supported")
            if round(angle / 90) % 2:
                w, h = h, w
            mx, my = margin(tree, fp, pad, layer, w, h)
            x, y = absolute(fp, pad)
            expected.setdefault(ref, []).append((x, -y, w + 2 * mx, h + 2 * my))
    actual = {}
    for ref, x, y, aperture in read_gerber(path):
        actual.setdefault(ref, []).append((x, y, *aperture_size(path, aperture)))
    problems = []
    for ref in sorted(expected.keys() | actual.keys(), key=str):
        missing, extra = unmatched(expected.get(ref, []), actual.get(ref, []))
        if missing or extra:
            problems.append(f"{ref}: missing {missing}, extra {extra}")
    if problems:
        raise ValueError(f"{path}: " + "; ".join(problems))
    return sum(map(len, expected.values()))


def read_drill(path):
    """Holes of an Excellon file as (x, y, x2, y2, diameter) in mm, Y up."""
    lines = [l.strip() for l in path.read_text().splitlines() if l.strip()]
    if lines[0] != "M48" or lines[-1] != "M30":
        raise ValueError(f"{path}: incomplete drill file")
    unit = 25.4 if "INCH" in lines else 1.0
    if "METRIC" not in lines and "INCH" not in lines:
        raise ValueError(f"{path}: drill units not stated")
    tools, holes, tool, route = {}, [], None, None

    def point(text):
        match = re.fullmatch(r"X(-?[\d.]+)Y(-?[\d.]+)", text)
        if not match or "." not in text:
            raise ValueError(f"{path}: unsupported coordinates {text}")
        return float(match[1]) * unit, float(match[2]) * unit

    for line in lines[1:-1]:
        if line.startswith(";") or line in ("%", "G90", "G05", "METRIC", "INCH") or line.startswith("FMAT"):
            continue
        if match := re.fullmatch(r"T(\d+)C([\d.]+)", line):
            tools[match[1]] = float(match[2]) * unit
        elif match := re.fullmatch(r"T(\d+)", line):
            tool = match[1]
        elif "G85" in line:
            start, end = line.split("G85")
            holes.append((*point(start), *point(end), tools[tool]))
        elif line.startswith("G00"):
            route = [point(line[3:])]
        elif line == "M15" and route:
            pass
        elif line.startswith("G01") and route:
            route.append(point(line[3:]))
        elif line == "M16" and route:
            holes.append((*route[0], *route[-1], tools[tool]))
            route = None
        elif line.startswith(("X", "Y")):
            x, y = point(line)
            holes.append((x, y, x, y, tools[tool]))
        else:
            raise ValueError(f"{path}: unsupported drill command {line}")
    return holes


def expected_holes(tree):
    """Plated and unplated holes of the board as read_drill returns them."""
    holes = {"PTH": [], "NPTH": []}
    for via in children(tree, "via"):
        x, y, _ = location(via)
        d = number(child(via, "drill")[1])
        holes["PTH"].append((x, -y, x, -y, d))
    for fp in children(tree, "footprint"):
        for pad in children(fp, "pad"):
            drill = child(pad, "drill")
            if not drill:
                continue
            dims = [number(d) for d in drill[1:] if isinstance(d, str) and d != "oval"]
            d, length = min(dims[0], dims[-1]), max(dims[0], dims[-1])
            x, y = absolute(fp, pad)
            # A slot runs along its longer drill axis, in the pad's frame.
            angle = math.radians(location(pad)[2] + (90 if dims[-1] > dims[0] else 0))
            half = (length - d) / 2
            dx, dy = half * math.cos(angle), -half * math.sin(angle)
            ends = sorted([(x - dx, -(y - dy)), (x + dx, -(y + dy))])
            holes["NPTH" if pad[2] == "np_thru_hole" else "PTH"].append((*ends[0], *ends[1], d))
    return holes


def check_drills(directory, tree):
    for kind, expected in expected_holes(tree).items():
        path = directory / f"board-{kind}.drl"
        # Either end of a slot may come first.
        actual = [
            (*sorted([(a, b), (c, d)])[0], *sorted([(a, b), (c, d)])[1], dia)
            for a, b, c, d, dia in read_drill(path)
        ]
        missing, extra = unmatched(expected, actual, 0.005)
        if missing or extra:
            raise ValueError(f"{path}: missing holes {missing}, extra {extra}")


def assembly_files(directory, fps, assembly, parts):
    # Exclude unpopulated footprint-only items from both assembly files.
    populate = {
        r for r, mpn in assembly.items() if not parts[mpn].get("footprint_only")
    }
    with (directory / "positions.csv").open() as source:
        reader = csv.DictReader(source)
        columns = {name.lower(): name for name in reader.fieldnames}
        try:
            ref_, x_, y_, rot_, side_ = (
                columns[k] for k in ("ref", "posx", "posy", "rot", "side")
            )
        except KeyError as error:
            raise ValueError(f"positions.csv: missing column {error}") from None
        rows = [row for row in reader if row[ref_] in populate]
    if sorted(row[ref_] for row in rows) != sorted(populate):
        raise ValueError("placement references do not match BOM")
    with (directory / "placement.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["Ref", "PosX", "PosY", "Rot", "Side"])
        for row in sorted(rows, key=lambda r: r[ref_]):
            ref = row[ref_]
            x, y, a = location(fps[ref])
            turn = (float(row[rot_]) - a + 180) % 360 - 180
            if (
                abs(float(row[x_]) - x) > TOLERANCE
                or abs(-float(row[y_]) - y) > TOLERANCE
                or abs(turn) > 0.01
                or row[side_].lower() not in ("top", "front")
            ):
                raise ValueError(f"{ref}: incorrect placement {dict(row)}")
            writer.writerow([ref, row[x_], row[y_], row[rot_], "top"])
    with (directory / "bom.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(
            ["Refs", "Qty", "Manufacturer", "MPN", "LCSC", "Footprint", "Value"]
        )
        for mpn in sorted({assembly[r] for r in populate}):
            part = parts[mpn]
            refs = sorted(r for r in populate if assembly[r] == mpn)
            writer.writerow(
                [
                    ",".join(refs),
                    len(refs),
                    part["manufacturer"],
                    mpn,
                    part["lcsc"],
                    part["footprint"],
                    part["value"],
                ]
            )


def verify(source, out):
    def read(path):
        return json.loads(path.read_text())

    def run(*args):
        subprocess.run(["kicad-cli", "pcb", *args, board], check=True)

    catalog = ROOT / "catalog"
    parts, assembly, patterns = [
        read(catalog / f"{key}.json") for key in ("parts", "assembly", "footprints")
    ]
    tree = parse_sexpr(source.read_text())
    fps = check_board(tree, parts, assembly, patterns)
    if not compare(str(REFERENCE), str(source)):
        raise ValueError("board differs from reference")
    out.mkdir(parents=True, exist_ok=False)
    version = subprocess.run(
        ["kicad-cli", "version"], check=True, capture_output=True, text=True
    ).stdout.strip()
    (out / "kicad-version.txt").write_text(version + "\n")
    board = out / "board.kicad_pcb"
    shutil.copyfile(source, board)
    project = read(REFERENCE.with_suffix(".kicad_pro"))
    original = source.with_suffix(".kicad_pro")
    if original.exists():
        project["text_variables"] = read(original).get("text_variables", {})
    settings = project["board"]["design_settings"]
    if settings.get("drc_exclusions"):
        raise ValueError("unexpected project DRC exclusions")
    for key in (
        "track_width",
        "clearance",
        "hole_clearance",
        "shorting_items",
        "unconnected_items",
        "copper_edge_clearance",
        "starved_thermal",
        "items_not_allowed",
    ):
        if settings["rule_severities"].get(key) != "error":
            raise ValueError(f"disabled or missing DRC rule: {key}")
    rules = settings["rules"]
    for key, minimum in {
        "min_track_width": 0.2,
        "min_hole_clearance": 0.25,
        "min_copper_edge_clearance": 0.5,
    }.items():
        if rules.get(key, 0) < minimum:
            raise ValueError(f"relaxed or missing project rule: {key}")
    if not project["net_settings"]["classes"] or any(
        c["clearance"] < 0.2 for c in project["net_settings"]["classes"]
    ):
        raise ValueError("relaxed clearance")
    board.with_suffix(".kicad_pro").write_text(json.dumps(project, indent=2))
    run(
        "drc",
        "--refill-zones",
        "--save-board",
        "--format",
        "json",
        "-o",
        out / "drc.json",
    )
    check_drc(read(out / "drc.json"))
    # Re-read KiCad's saved copy to catch changes during serialization.
    tree = parse_sexpr(board.read_text())
    fps = check_board(tree, parts, assembly, patterns)
    layers = (
        "F.Cu,B.Cu,F.Mask,B.Mask,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,Edge.Cuts"
    )
    run("export", "gerbers", "--no-protel-ext", "--layers", layers, "-o", out)
    gerbers = list(out.glob("*.gbr"))
    if len(gerbers) != len(layers.split(",")):
        raise ValueError("missing Gerbers")
    for gerber in gerbers:
        read_gerber(gerber)
    # Includes U7's exposed ground lands.
    for layer in ("F_Mask", "B_Mask", "F_Paste", "B_Paste"):
        check_flashes(out / f"board-{layer}.gbr", tree)
    run("export", "drill", "--excellon-separate-th", "-o", out)
    check_drills(out, tree)
    run(
        "export", "pos", "--format", "csv", "--units", "mm", "-o", out / "positions.csv"
    )
    assembly_files(out, fps, assembly, parts)
    for side in ("F", "B"):
        run(
            "export",
            "svg",
            "--mode-single",
            "--fit-page-to-board",
            "--exclude-drawing-sheet",
            "--layers",
            f"{side}.Silkscreen,{side}.Cu,Edge.Cuts",
            *(["--mirror"] if side == "B" else []),
            "-o",
            out / f"{side}.svg",
        )
    print(f"Review artifacts verified in {out} ({version})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args()
    verify(args.board, args.output)
