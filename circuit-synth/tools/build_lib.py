#!/usr/bin/env python3
"""Build the project-local KiCad library used by the circuit-synth port.

    lib/bedpresence.kicad_sym   symbols of the atomic parts (from elec/src/parts)
                                plus a TC2050 symbol
    lib/bedpresence.pretty/     every footprint used on the reference board,
                                pulled out of elec/layout/default/default.kicad_pcb
                                (so they are byte-for-byte the footprints atopile
                                placed, not "similar" KiCad stock ones)

Needs KiCad's pcbnew Python module (run inside `nix develop .#circuit-synth`).
The output is committed; rerun only when a part changes.
"""

import re
import sys
from pathlib import Path



ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "circuit-synth" / "lib"
BOARD = ROOT / "elec" / "layout" / "default" / "default.kicad_pcb"
PARTS = ROOT / "elec" / "src" / "parts"

# symbol file -> name in our library (KiCad is fine with "(", but keep ids plain)
SYMBOLS = {
    "Advanced_Monolithic_Systems_AMS1117_3_3/AMS1117-3.3.kicad_sym": "AMS1117-3.3",
    "ALPSALPINE_SKRPACE010/SKRPACE010.kicad_sym": "SKRPACE010",
    "Espressif_Systems_ESP32_S3_WROOM_1_N16R2/ESP32-S3-WROOM-1(N16R2).kicad_sym": "ESP32-S3-WROOM-1-N16R2",
    "Microchip_Tech_MCP41010_I_SN/MCP41010-I_SN.kicad_sym": "MCP41010-I_SN",
    "Ningbo_Kangnex_Elec_WJ127_5_0_02P_14_00A/WJ127-5.0-2P.kicad_sym": "WJ127-5.0-2P",
    "Shenzhen_Kinghelm_Elec_KH_TYPE_C_16P/KH-TYPE-C-16P.kicad_sym": "KH-TYPE-C-16P",
}

# TC2050-IDC has no symbol upstream (atopile's has_part_removed); a plain one.
TC2050_PINS = [  # number, name, side
    ("1", "VREF", "L"), ("2", "TMS", "R"), ("3", "GND", "L"), ("4", "TCK", "R"),
    ("5", "GND", "L"), ("6", "TDO", "R"), ("7", "NC7", "L"), ("8", "TDI", "R"),
    ("9", "NC9", "L"), ("10", "~{RST}", "R"),
]


def tc2050_symbol():
    pins = []
    for i, (num, name, side) in enumerate(TC2050_PINS):
        y = 5.08 - (i // 2) * 2.54
        x, rot = (-10.16, 0) if side == "L" else (10.16, 180)
        etype = "no_connect" if name.startswith("NC") else "passive"
        pins.append(
            f'\t\t\t(pin {etype} line (at {x} {y} {rot}) (length 2.54)\n'
            f'\t\t\t\t(name "{name}" (effects (font (size 1.27 1.27))))\n'
            f'\t\t\t\t(number "{num}" (effects (font (size 1.27 1.27))))\n\t\t\t)'
        )
    return (
        '\t(symbol "TC2050-IDC"\n'
        '\t\t(exclude_from_sim no) (in_bom no) (on_board yes)\n'
        '\t\t(property "Reference" "U" (at 0 8.89 0) (effects (font (size 1.27 1.27))))\n'
        '\t\t(property "Value" "TC2050-IDC" (at 0 -8.89 0) (effects (font (size 1.27 1.27))))\n'
        '\t\t(property "Footprint" "bedpresence:TAG-CONNECT_TC2050-IDC" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        '\t\t(property "Datasheet" "https://www.tag-connect.com/wp-content/uploads/bsk-pdf-manager/TC2050-IDC_Datasheet_8.pdf" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        '\t\t(property "Description" "Tag-Connect TC2050 10-pin plug-of-nails JTAG footprint" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))\n'
        '\t\t(symbol "TC2050-IDC_0_1"\n'
        '\t\t\t(rectangle (start -7.62 7.62) (end 7.62 -7.62) (stroke (width 0.254) (type default)) (fill (type background)))\n'
        '\t\t)\n'
        '\t\t(symbol "TC2050-IDC_1_1"\n' + "\n".join(pins) + "\n\t\t)\n\t)"
    )


CIRCLE = re.compile(
    r"\(circle(\s+)\(center ([-\d.]+) ([-\d.]+)\)(\s+)\(end ([-\d.]+) ([-\d.]+)\)")


def fix_circles(text):
    """atopile's faebryk_convert writes circles as (center)(end); KiCad's
    symbol format wants (center)(radius), and KiCad 10 refuses the file."""
    def sub(m):
        ws1, cx, cy, ws2, ex, ey = m.groups()
        r = ((float(ex) - float(cx)) ** 2 + (float(ey) - float(cy)) ** 2) ** 0.5
        return f"(circle{ws1}(center {cx} {cy}){ws2}(radius {round(r, 4)})"
    return CIRCLE.sub(sub, text)


def build_symbols():
    out = ['(kicad_symbol_lib\n\t(version 20241229)\n\t(generator "bedpresence_build_lib")']
    for rel, name in SYMBOLS.items():
        # faebryk_convert has no pin electrical types; "unspecified" makes
        # ERC warn on every connection, so call them passive.
        text = fix_circles((PARTS / rel).read_text()).replace(
            "(pin unspecified ", "(pin passive ")
        old = re.search(r'\(symbol "([^"]+)"', text).group(1)
        body = text[text.index("\t(symbol "): text.rindex(")")].rstrip()
        out.append(body.replace(f'"{old}', f'"{name}'))
    out.append(tc2050_symbol())
    (LIB / "bedpresence.kicad_sym").write_text("\n".join(out) + "\n)\n")


# atopile's per-instance part data; the schematic symbol carries what we need
DROP_FIELDS = ("LCSC", "Manufacturer", "Partnumber", "lcsc_id", "package",
               "resistance", "capacitance", "max_power", "max_voltage",
               "temperature_coefficient")


def save_footprint(name, pretty):
    """Copy the first footprint called `name` off the board into `pretty`.

    Runs once per process: after one PCB_IO.FootprintSave() the SWIG wrappers
    of KiCad 10's pcbnew module stop working (and the interpreter segfaults
    on exit), so build_footprints() forks a fresh interpreter per footprint.
    """
    import pcbnew

    board = pcbnew.LoadBoard(str(BOARD))
    fp = next(f for f in board.GetFootprints()
              if f.GetFPIDAsString().split(":")[-1] == name)
    fp.SetOrientationDegrees(0)  # in-memory only; the board is never saved
    fp.SetPosition(pcbnew.VECTOR2I(0, 0))
    for pad in fp.Pads():
        pad.SetNetCode(0)
    for field in list(fp.GetFields()):
        fname = field.GetName()
        if fname.startswith(("PARAM_", "atopile", "__atopile")) or fname in DROP_FIELDS:
            fp.Remove(field)
    fp.SetReference("REF**")
    fp.SetValue(name)
    fp.SetFPID(pcbnew.LIB_ID("bedpresence", name))
    pcbnew.PCB_IO_KICAD_SEXPR().FootprintSave(str(pretty), fp)
    # the datasheet is per part, not per footprint (KiCad 10's SWIG can't
    # set a field's text here, so blank it in the file)
    out = pretty / f"{name}.kicad_mod"
    out.write_text(re.sub(r'\(property "Datasheet" "[^"]*"', '(property "Datasheet" ""',
                          out.read_text()))


def build_footprints():
    import subprocess

    pretty = LIB / "bedpresence.pretty"
    pretty.mkdir(parents=True, exist_ok=True)
    for f in pretty.glob("*.kicad_mod"):
        f.unlink()
    names = sorted(set(re.findall(r'^\t\(footprint "[^":]*:([^"]+)"',
                                  BOARD.read_text(), re.M)))
    for name in names:
        # exit status is garbage (pcbnew segfaults at teardown); check the file
        subprocess.run([sys.executable, __file__, "--footprint", name],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not (pretty / f"{name}.kicad_mod").exists():
            sys.exit(f"failed to extract footprint {name}")
    print(f"{len(names)} footprints -> {pretty}", file=sys.stderr)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--footprint"]:
        save_footprint(sys.argv[2], LIB / "bedpresence.pretty")
        sys.exit(0)
    LIB.mkdir(parents=True, exist_ok=True)
    build_symbols()
    build_footprints()
