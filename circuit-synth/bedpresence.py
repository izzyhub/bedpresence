#!/usr/bin/env python3
"""bedpresence: ESP32-S3 bed-presence sensor (circuit-synth port).

USB-C 5V -> AMS1117 3V3 -> ESP32-S3-WROOM-1. Four FSR channels, each an
MCP41010 digipot (as a rheostat) in a divider with the FSR, RC-filtered into
an ADC1 pin; the pots share one write-only SPI bus with a chip select each.
TC2050 JTAG, EN reset button, four grounded M3 holes.

    python3 bedpresence.py [OUTDIR]      # default: ./kicad

writes OUTDIR/bedpresence/{bedpresence.kicad_pro,.kicad_sch,...} (a KiCad 10
project with one hierarchical sheet per block) and OUTDIR/bedpresence.net
(circuit-synth's own KiCad netlist).
"""

import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

# circuit-synth finds symbols only via KICAD_SYMBOL_DIR (a ':'-list). Add the
# project library, and fall back to KiCad 10's versioned variable, which is
# all that Nix's KiCad wrapper sets (upstream #620).
os.environ["KICAD_SYMBOL_DIR"] = ":".join(filter(None, [
    str(HERE / "lib"),
    os.environ.get("KICAD_SYMBOL_DIR") or os.environ.get("KICAD10_SYMBOL_DIR"),
]))

from circuit_synth import Net, circuit  # noqa: E402

from blocks import (Jtag, Spi, Usb2, esp32_s3, fsr_channel, jtag_tc2050,
                    ldo_3v3, mounting_holes, usb_c_power)  # noqa: E402

# FSR channel n: chip-select pin, ADC1 pin, and the designators the
# reference board gave its parts.
FSR_CHANNELS = [
    # n  CS      ADC    pot   conn  limit  filter_r filter_c decoupling
    (1, "IO11", "IO1", "U1", "P1", "R8", "R4", "C10", "C6"),
    (2, "IO15", "IO2", "U2", "P2", "R9", "R5", "C11", "C7"),
    (3, "IO16", "IO4", "U3", "P3", "R10", "R6", "C12", "C8"),
    (4, "IO17", "IO5", "U4", "P4", "R11", "R7", "C13", "C9"),
]
SPI_PINS = {"sck": "IO12", "mosi": "IO13"}


@circuit(name="bedpresence")
def bedpresence():
    """ESP32-S3 bed-presence sensor: 4 FSR channels with digipot ranging."""
    gnd = Net("GND")
    v5 = Net("+5V")
    v3v3 = Net("+3V3")

    usb = Usb2(Net("USB_DP"), Net("USB_DM"))
    jtag = Jtag(Net("JTAG_TCK"), Net("JTAG_TMS"), Net("JTAG_TDI"), Net("JTAG_TDO"))
    spi = Spi(Net("SPI_SCK"), Net("SPI_MOSI"))

    gpio = {SPI_PINS["sck"]: spi.sck, SPI_PINS["mosi"]: spi.mosi}
    channels = []
    for n, cs_pin, adc_pin, *refs in FSR_CHANNELS:
        cs, adc = Net(f"POT{n}_CS"), Net(f"FSR{n}_ADC")
        gpio[cs_pin], gpio[adc_pin] = cs, adc
        names = ("pot", "connector", "limit", "filter_r", "filter_c", "decoupling")
        channels.append((n, cs, adc, dict(zip(names, refs))))

    usb_c_power(v5, gnd, usb)
    ldo_3v3(v5, v3v3, gnd)
    esp32_s3(v3v3, gnd, usb, jtag, gpio)
    jtag_tc2050(v3v3, gnd, jtag)
    for n, cs, adc, refs in channels:
        fsr_channel(n, v3v3, gnd, spi, cs, adc, refs)
    mounting_holes(gnd)


def write_lib_tables(project):
    """circuit-synth writes no library tables. Point KiCad at lib/, and at the
    stock libraries too so ERC works without a global sym-lib-table (CI)."""
    lib = "${KIPRJMOD}/" + os.path.relpath(HERE / "lib", project)
    tables = {
        "sym": {"bedpresence": f"{lib}/bedpresence.kicad_sym",
                "Device": "${KICAD10_SYMBOL_DIR}/Device.kicad_sym",
                "Mechanical": "${KICAD10_SYMBOL_DIR}/Mechanical.kicad_sym",
                "power": "${KICAD10_SYMBOL_DIR}/power.kicad_sym"},
        "fp": {"bedpresence": f"{lib}/bedpresence.pretty"},
    }
    for kind, libs in tables.items():
        rows = "".join(f'  (lib (name "{name}")(type "KiCad")(uri "{uri}")(options "")(descr ""))\n'
                       for name, uri in libs.items())
        (project / f"{kind}-lib-table").write_text(
            f"({kind}_lib_table\n  (version 7)\n{rows})\n")


def main(outdir):
    outdir = Path(outdir).resolve()
    project = outdir / "bedpresence"
    # circuit-synth "updates" an existing project in place, and that path is
    # buggy upstream (#622, #623): always generate from scratch.
    shutil.rmtree(project, ignore_errors=True)
    outdir.mkdir(parents=True, exist_ok=True)

    board = bedpresence()
    board.generate_kicad_netlist(str(outdir / "bedpresence.net"))
    result = board.generate_kicad_project(
        str(project),
        generate_pcb=False,  # PCB generation was removed from the open-source release
        force_regenerate=True,
        update_source_refs=False,  # default True rewrites *this file* in place
    )
    if not result.get("success"):
        sys.exit(f"circuit-synth failed: {result.get('error')}")
    write_lib_tables(project)
    print(project / "bedpresence.kicad_sch")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else HERE / "kicad")
