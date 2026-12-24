"""Check a KiCad PCB against the vendored catalog and export review artifacts."""

import argparse
import csv
import json
import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

from bedpresence import check_board, check_drc
from footprints import location
from netlist import child, children, compare, parse_sexpr

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "layout/default/default.kicad_pcb"


def check_flashes(path, module):
    """Read KiCad 10 X2 rectangular flashes in mm at 4.6 precision."""
    text = path.read_text()
    if "%FSLAX46Y46*%" not in text or "%MOMM*%" not in text:
        raise ValueError(f"unexpected Gerber format: {path}")
    ref = aperture = None
    apertures = {}
    hits = Counter()
    for line in text.splitlines():
        if line.startswith("%TO.C,"):
            ref = line[6:-2]
        elif line == "%TD*%":
            ref = None
        elif match := re.fullmatch(r"%ADD(\d+)R,([\d.]+)X([\d.]+)\*%", line):
            apertures[match[1]] = tuple(map(float, match.groups()[1:]))
        elif match := re.fullmatch(r"D(\d+)\*", line):
            aperture = match[1]
        elif match := re.fullmatch(r"X(-?\d+)Y(-?\d+)D03\*", line):
            if ref == "U5" and "Paste" in path.name:
                raise ValueError("paste on programming contacts")
            if ref == "U7":
                hits[int(match[1]), int(match[2]), apertures.get(aperture)] += 1
    # WROOM at 90 degrees. Include perimeter pads as well as the nine exposed lands.
    x, y, _ = location(module)
    expected = Counter()
    for pad in children(module, "pad"):
        if not pad[1]:
            continue
        dx, dy, angle = location(pad)
        w, h = map(float, child(pad, "size")[1:])
        size = (h, w) if angle % 180 == 90 else (w, h)
        expected[round((x + dy) * 1e6), round((dx - y) * 1e6), size] += 1
    if hits != expected or sum(hits.values()) != 49:
        raise ValueError(
            f"{path}: U7 mask/paste mismatch: missing {expected - hits}, extra {hits - expected}"
        )


def check_drills(directory, tree):
    expected = Counter({"PTH": len(children(tree, "via"))})
    for fp in children(tree, "footprint"):
        for pad in children(fp, "pad"):
            if child(pad, "drill"):
                expected["NPTH" if pad[2] == "np_thru_hole" else "PTH"] += 1
    for kind in ("PTH", "NPTH"):
        lines = (directory / f"board-{kind}.drl").read_text().splitlines()
        if (
            lines[0] != "M48"
            or lines[-1] != "M30"
            or sum(l.startswith("X") for l in lines) != expected[kind]
        ):
            raise ValueError(f"{kind} drill count or format changed")


def assembly_files(directory, fps, assembly, parts):
    # Exclude unpopulated footprint-only items from both assembly files.
    populate = {
        r for r, mpn in assembly.items() if not parts[mpn].get("footprint_only")
    }
    with (directory / "positions.csv").open() as source:
        rows = [row for row in csv.DictReader(source) if row["Ref"] in populate]
    if Counter(row["Ref"] for row in rows) != Counter(populate):
        raise ValueError("placement references do not match BOM")
    with (directory / "placement.csv").open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerow(["Ref", "PosX", "PosY", "Rot", "Side"])
        for row in rows:
            ref = row["Ref"]
            x, y, a = location(fps[ref])
            if (
                float(row["PosX"]),
                -float(row["PosY"]),
                float(row["Rot"]) % 360,
                row["Side"],
            ) != (x, y, a, "top"):
                raise ValueError(f"{ref}: incorrect placement")
            writer.writerow([ref, row["PosX"], row["PosY"], row["Rot"], row["Side"]])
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
        if settings["rule_severities"][key] != "error":
            raise ValueError(f"disabled DRC rule: {key}")
    rules = settings["rules"]
    for key, minimum in {
        "min_track_width": 0.2,
        "min_hole_clearance": 0.25,
        "min_copper_edge_clearance": 0.5,
    }.items():
        if rules[key] < minimum:
            raise ValueError(f"relaxed project rule: {key}")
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
    if len(gerbers) != len(layers.split(",")) or any(
        not g.read_text().rstrip().endswith("M02*") for g in gerbers
    ):
        raise ValueError("incomplete Gerbers")
    for layer in ("Mask", "Paste"):
        check_flashes(out / f"board-F_{layer}.gbr", fps["U7"])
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
    print("Review artifacts verified in", out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    parser.add_argument("output", type=Path, help="new directory")
    args = parser.parse_args()
    verify(args.board, args.output)
