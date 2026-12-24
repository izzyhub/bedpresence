"""Reusable sub-circuits. Each @circuit becomes a hierarchical sheet.

Reference designators are passed in explicitly: the port has to keep the
designators of the hand-routed reference board (atopile annotated it), and
circuit-synth would otherwise number parts in creation order.
"""

from collections import namedtuple

from circuit_synth import Net, circuit

from parts import (C, R, ams1117_3v3, pwr_flag, esp32_s3_wroom_1, mcp41010,
                   mounting_hole_m3, screw_terminal_2p, tactile_switch, tc2050,
                   usb_c_receptacle)

Usb2 = namedtuple("Usb2", "dp dm")
Jtag = namedtuple("Jtag", "tck tms tdi tdo")
Spi = namedtuple("Spi", "sck mosi")  # the pots are write-only: no MISO


@circuit(name="usb_c_power")
def usb_c_power(vbus, gnd, usb):
    """USB-C receptacle as a 5V sink: 5.1k CC pull-downs, USB 2.0 data."""
    j = usb_c_receptacle("USB1")
    j["VBUS"] += vbus  # A4 A9 B4 B9
    j["GND"] += gnd  # A1 A12 B1 B12
    j["EP"] += gnd  # shell tabs
    j["A6"] += usb.dp
    j["B6"] += usb.dp
    j["A7"] += usb.dm
    j["B7"] += usb.dm
    for cc, ref in (("CC1", "R2"), ("CC2", "R3")):
        net = Net(f"USB_{cc}")
        j[cc] += net
        r = R(ref, "5.1k")
        r[1] += net
        r[2] += gnd


@circuit(name="ldo_3v3")
def ldo_3v3(vin, vout, gnd):
    """AMS1117-3.3 LDO with 10uF in / 22uF out (tantalum-free: 22uF MLCC)."""
    u = ams1117_3v3("U6")
    u["VIN"] += vin
    u["VOUT"] += vout  # tab and pin 2
    u["GND"] += gnd
    for ref, value, rail in (("C1", "10u", vin), ("C2", "22u", vout)):
        c = C(ref, value)
        c[1] += rail
        c[2] += gnd
    # The regulator's pins are untyped (passive), so tell ERC these rails
    # are driven. (Must live in a sub-sheet: any part on the root sheet
    # makes circuit-synth split the nets between sibling sheets, #623.)
    pwr_flag("#FLG01")[1] += vout
    pwr_flag("#FLG02")[1] += gnd


@circuit(name="esp32_s3")
def esp32_s3(v3v3, gnd, usb, jtag, gpio):
    """ESP32-S3-WROOM-1 with bulk + HF decoupling and an EN reset button.

    `gpio` maps module pin names ("IO12") to the nets they drive, so the
    pin assignment lives in one place at the top level.
    """
    u = esp32_s3_wroom_1("U7")
    u["3V3"] += v3v3
    u["GND"] += gnd  # pins 1, 40, 41 (EP)
    for ref, value in (("C3", "10u"), ("C4", "10u"), ("C5", "100n")):
        c = C(ref, value)
        c[1] += v3v3
        c[2] += gnd

    u["IO20"] += usb.dp
    u["IO19"] += usb.dm
    u["IO39"] += jtag.tck
    u["IO42"] += jtag.tms
    u["IO41"] += jtag.tdi
    u["IO40"] += jtag.tdo
    for pin, net in gpio.items():
        u[pin] += net

    # EN (CHIP_PU): 10k pull-up, 1uF power-on delay (Espressif recommends
    # ~1uF so EN rises after the rail), and a button to ground for reset.
    en = Net("ESP_EN")
    u["EN"] += en
    pullup = R("R1", "10k")
    pullup[1] += v3v3
    pullup[2] += en
    cap = C("C14", "1u")
    cap[1] += en
    cap[2] += gnd
    sw = tactile_switch("SW1")
    sw[1] += en
    sw[2] += en
    sw[3] += gnd
    sw[4] += gnd


@circuit(name="jtag_tc2050")
def jtag_tc2050(vref, gnd, jtag):
    """Tag-Connect TC2050 JTAG pads. VREF is 3V3: the probe level-shifts to
    it, and the ESP32-S3's JTAG pins are 3V3 logic."""
    j = tc2050("U5")
    j["VREF"] += vref
    j["GND"] += gnd  # pins 3 and 5
    j["TCK"] += jtag.tck
    j["TMS"] += jtag.tms
    j["TDI"] += jtag.tdi
    j["TDO"] += jtag.tdo


@circuit  # unnamed, so instances become sheets fsr_channel_1.._4
def fsr_channel(n, v3v3, gnd, spi, cs, adc, refs):
    """One force-sensing-resistor channel.

        3V3 -- [3.9k limit] -- [digipot as rheostat] -- sense -- [FSR] -- GND
                                                          |
                                             [1k]-- ADC --[100nF]-- GND

    PW0 (wiper) is tied to PB0 so the pot is a 2-terminal variable
    resistor; otherwise PA0-PB0 is a fixed 10k and SPI writes do nothing.
    The limit resistor keeps the wiper current under the MCP41010's 1mA
    absolute max when a hard-pressed FSR drops to a few hundred ohms. The
    1k/100nF RC filters noise from the long FSR leads and gives the ADC a
    low-impedance source. ADC1 pins only: ADC2 is unusable with WiFi on.
    """
    pot = mcp41010(refs["pot"])
    pot["VDD"] += v3v3
    pot["VSS"] += gnd
    pot["SCK"] += spi.sck
    pot["SI"] += spi.mosi
    pot["~{CS}"] += cs
    decoupling = C(refs["decoupling"], "100n")
    decoupling[1] += v3v3
    decoupling[2] += gnd

    pot_top, sense = Net(f"FSR{n}_POT_A"), Net(f"FSR{n}_SENSE")
    limit = R(refs["limit"], "4.02k")  # 3.9k +/-5% asked; 4.02k 1% picked
    limit[1] += v3v3
    limit[2] += pot_top
    pot["PA0"] += pot_top
    pot["PW0"] += sense
    pot["PB0"] += sense

    fsr = screw_terminal_2p(refs["connector"])
    fsr[1] += sense
    fsr[2] += gnd

    filt_r = R(refs["filter_r"], "1k")
    filt_r[1] += sense
    filt_r[2] += adc
    filt_c = C(refs["filter_c"], "100n")
    filt_c[1] += adc
    filt_c[2] += gnd


@circuit(name="mounting_holes")
def mounting_holes(gnd):
    """Four plated M3 holes, tied to ground."""
    for i in range(1, 5):
        mounting_hole_m3(f"H{i}")[1] += gnd
