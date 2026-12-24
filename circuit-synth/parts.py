"""Part catalogue for the bedpresence board.

Every part is pinned to the exact LCSC/MPN the atopile build picked (see
`python3 elec/tools/netlist.py dump`); circuit-synth has no parametric part
picker, so "a 1k 0402 resistor" has to be spelled out once, here.

Symbols come from KiCad's stock libraries (Device, Mechanical) or the
project library in lib/ (built by tools/build_lib.py from elec/src/parts);
footprints all come from lib/bedpresence.pretty, which holds the exact
footprints of the reference board.
"""

from collections import namedtuple

from circuit_synth import Component

FP = "bedpresence:"
SYM = "bedpresence:"

# ---------------------------------------------------------------- passives

Passive = namedtuple("Passive", "lcsc mpn manufacturer footprint")

UNIROYAL = "UNI-ROYAL(Uniroyal Elec)"
SAMSUNG = "Samsung Electro-Mechanics"

RESISTORS = {  # value -> part (all 0402, 1%)
    "1k": Passive("C11702", "0402WGF1001TCE", UNIROYAL, "R0402"),
    "4.02k": Passive("C43251", "0402WGF4021TCE", UNIROYAL, "R0402"),
    "5.1k": Passive("C25905", "0402WGF5101TCE", UNIROYAL, "R0402"),
    "10k": Passive("C25744", "0402WGF1002TCE", UNIROYAL, "R0402"),
}

CAPACITORS = {  # value -> part
    "100n": Passive("C1525", "CL05B104KO5NNNC", SAMSUNG, "C0402"),
    "1u": Passive("C52923", "CL05A105KA5NQNC", SAMSUNG, "C0402"),
    "10u": Passive("C15850", "CL21A106KAYNNNE", SAMSUNG, "C0805"),
    "22u": Passive("C45783", "CL21A226MAQNNNE", SAMSUNG, "C0805"),
}


def _part(symbol, ref, value, footprint, lcsc=None, mpn=None, manufacturer=None, **kw):
    fields = {k: v for k, v in
              (("LCSC", lcsc), ("MPN", mpn), ("Manufacturer", manufacturer)) if v}
    return Component(symbol=symbol, ref=ref, value=value,
                     footprint=FP + footprint, **fields, **kw)


def R(ref, value):
    p = RESISTORS[value]
    return _part("Device:R", ref, value, p.footprint, p.lcsc, p.mpn, p.manufacturer)


def C(ref, value):
    p = CAPACITORS[value]
    return _part("Device:C", ref, value, p.footprint, p.lcsc, p.mpn, p.manufacturer)


# ------------------------------------------------------------ atomic parts


def esp32_s3_wroom_1(ref):
    return _part(SYM + "ESP32-S3-WROOM-1-N16R2", ref, "ESP32-S3-WROOM-1-N16R2",
                 "WIRELM-SMD_ESP32-S3-WROOM-1",
                 "C2913205", "ESP32-S3-WROOM-1-N16R2", "Espressif Systems")


def ams1117_3v3(ref):
    return _part(SYM + "AMS1117-3.3", ref, "AMS1117-3.3",
                 "SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR",
                 "C6186", "AMS1117-3.3", "Advanced Monolithic Systems")


def mcp41010(ref):
    """MCP41010 10k single-channel SPI digital potentiometer, SOIC-8."""
    return _part(SYM + "MCP41010-I_SN", ref, "MCP41010-I/SN",
                 "SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL",
                 "C17064", "MCP41010-I/SN", "Microchip Tech")


def usb_c_receptacle(ref):
    """16-pin USB 2.0 Type-C receptacle."""
    return _part(SYM + "KH-TYPE-C-16P", ref, "KH-TYPE-C-16P",
                 "USB-C-SMD_KH-TYPE-C-16P",
                 "C709357", "KH-TYPE-C-16P", "Shenzhen Kinghelm Elec")


def screw_terminal_2p(ref):
    """2-pin 5.0mm pluggable terminal block (FSR lead connector)."""
    return _part(SYM + "WJ127-5.0-2P", ref, "WJ127-5.0-02P-14-00A",
                 "CONN-TH_2P-P5.00_CPC3703CTR",
                 "C3703", "WJ127-5.0-02P-14-00A", "Ningbo Kangnex Elec")


def tactile_switch(ref):
    return _part(SYM + "SKRPACE010", ref, "SKRPACE010",
                 "KEY-SMD_4P-L4.2-W3.2-P2.20-LS4.6",
                 "C139797", "SKRPACE010", "ALPSALPINE")


def tc2050(ref):
    """Tag-Connect TC2050-IDC footprint (no part is placed)."""
    return _part(SYM + "TC2050-IDC", ref, "TC2050-IDC", "TAG-CONNECT_TC2050-IDC")


def mounting_hole_m3(ref):
    return _part("Mechanical:MountingHole_Pad", ref, "M3", "MountingHole_3.2_M3_Pad")


def pwr_flag(ref):
    """ERC marker: this net is driven (the LDO's pins are passive)."""
    return Component(symbol="power:PWR_FLAG", ref=ref)
