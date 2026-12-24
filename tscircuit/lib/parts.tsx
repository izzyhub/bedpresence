// Atomic parts: one footprint + one orderable part each.
//
// Footprints are the same KiCad footprints the atopile design used
// (footprints/, see scripts/import-footprints.sh). A <chip> with a .kicad_mod
// footprint gets *no ports* unless they are named in pinLabels, so every pad
// that carries a signal is listed here.
import type { ReactNode } from "react"
import { usePlacement } from "./placement"

import esp32Fp from "../footprints/WIRELM-SMD_ESP32-S3-WROOM-1.kicad_mod"
import mcp41010Fp from "../footprints/SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL.kicad_mod"
import ams1117Fp from "../footprints/SOT-223-3_L6.5-W3.4-P2.30-LS7.0-BR.kicad_mod"
import usbcFp from "../footprints/USB-C-SMD_KH-TYPE-C-16P.kicad_mod"
import terminalFp from "../footprints/CONN-TH_2P-P5.00_CPC3703CTR.kicad_mod"
import buttonFp from "../footprints/KEY-SMD_4P-L4.2-W3.2-P2.20-LS4.6.kicad_mod"
import tc2050Fp from "../footprints/TAG-CONNECT_TC2050-IDC.kicad_mod"
import holeFp from "../footprints/MountingHole_3.2_M3_Pad.kicad_mod"
import r0402Fp from "../footprints/R0402.kicad_mod"
import c0402Fp from "../footprints/C0402.kicad_mod"
import c0805Fp from "../footprints/C0805.kicad_mod"

type Connections = Record<string, string>
type PartProps = { name: string; connections?: Connections }

const lcsc = (part: string) => ({ supplierPartNumbers: { jlcpcb: [part] } })

// --- Passives ----------------------------------------------------------------
// atopile picked these from constraints; here they're pinned to the parts its
// picker chose (the parts on the reference board).

const resistors = {
  "1k": { part: "C11702", fp: r0402Fp }, // UNI-ROYAL 0402WGF1001TCE
  "4.02k": { part: "C43251", fp: r0402Fp }, // 0402WGF4021TCE
  "5.1k": { part: "C25905", fp: r0402Fp }, // 0402WGF5101TCE
  "10k": { part: "C25744", fp: r0402Fp }, // 0402WGF1002TCE
} as const

const capacitors = {
  "100nF": { part: "C1525", fp: c0402Fp }, // Samsung CL05B104KO5NNNC
  "1uF": { part: "C52923", fp: c0402Fp }, // CL05A105KA5NQNC
  "10uF": { part: "C15850", fp: c0805Fp }, // CL21A106KAYNNNE
  "22uF": { part: "C45783", fp: c0805Fp }, // CL21A226MAQNNNE
} as const

export const Resistor = (p: PartProps & { resistance: keyof typeof resistors }) => {
  const { part, fp } = resistors[p.resistance]
  return <resistor {...p} {...usePlacement(p.name)} footprint={fp} {...lcsc(part)} />
}

export const Capacitor = (p: PartProps & { capacitance: keyof typeof capacitors }) => {
  const { part, fp } = capacitors[p.capacitance]
  return <capacitor {...p} {...usePlacement(p.name)} footprint={fp} {...lcsc(part)} />
}

/** Capacitor from `pos` to `neg` (typically a rail and GND). */
export const Decoupling = (
  p: { name: string; capacitance: keyof typeof capacitors; pos: string; neg: string },
) => <Capacitor name={p.name} capacitance={p.capacitance} connections={{ pin1: p.pos, pin2: p.neg }} />

// --- Chips ---------------------------------------------------------------------

const chip = (footprint: string, part: string | undefined, pinLabels: Record<string, string>) =>
  (p: PartProps & { children?: ReactNode }) => (
    <chip
      {...p}
      {...usePlacement(p.name)}
      footprint={footprint}
      pinLabels={pinLabels}
      {...(part ? lcsc(part) : { doNotPlace: true })}
    />
  )

/** ESP32-S3-WROOM-1-N16R2 module. */
export const Esp32S3Wroom1 = chip(esp32Fp, "C2913205", {
  pin1: "GND1", pin2: "P3V3", pin3: "EN",
  pin4: "IO4", pin5: "IO5", pin6: "IO6", pin7: "IO7",
  pin8: "IO15", pin9: "IO16", pin10: "IO17", pin11: "IO18",
  pin12: "IO8", pin13: "IO19", pin14: "IO20", pin15: "IO3",
  pin16: "IO46", pin17: "IO9", pin18: "IO10", pin19: "IO11",
  pin20: "IO12", pin21: "IO13", pin22: "IO14", pin23: "IO21",
  pin24: "IO47", pin25: "IO48", pin26: "IO45", pin27: "IO0",
  pin28: "IO35", pin29: "IO36", pin30: "IO37", pin31: "IO38",
  pin32: "IO39", pin33: "IO40", pin34: "IO41", pin35: "IO42",
  pin36: "RXD0", pin37: "TXD0", pin38: "IO2", pin39: "IO1",
  pin40: "GND2", pin41: "GND3",
})

/** MCP41010 10k single digital potentiometer, SPI. */
export const Mcp41010 = chip(mcp41010Fp, "C17064", {
  pin1: "nCS", pin2: "SCK", pin3: "SI", pin4: "VSS",
  pin5: "PA0", pin6: "PW0", pin7: "PB0", pin8: "VDD",
})

/** AMS1117-3.3 LDO, SOT-223 (tab = VOUT). */
export const Ams1117_33 = chip(ams1117Fp, "C6186", {
  pin1: "GND", pin2: "VOUT", pin3: "VIN", pin4: "VOUT_TAB",
})

/** Kinghelm KH-TYPE-C-16P USB-C receptacle (USB 2.0 only). */
export const KhTypeC16p = chip(usbcFp, "C709357", {
  pin1: "SHIELD1", pin2: "SHIELD2", pin3: "SHIELD3", pin4: "SHIELD4",
  A1: "GND_A1", A12: "GND_A12", B1: "GND_B1", B12: "GND_B12",
  A4: "VBUS_A4", A9: "VBUS_A9", B4: "VBUS_B4", B9: "VBUS_B9",
  A5: "CC1", B5: "CC2",
  A6: "DP1", B6: "DP2", A7: "DN1", B7: "DN2",
  A8: "SBU1", B8: "SBU2",
})

/** Kangnex WJ127-5.0-2P 5mm screw terminal. */
export const ScrewTerminal2 = chip(terminalFp, "C3703", { pin1: "pin1", pin2: "pin2" })

/** ALPS SKRPACE010 4-pad tactile switch (1-2 and 3-4 are bonded inside). */
export const SkrpaceButton = chip(buttonFp, "C139797", {
  pin1: "A1", pin2: "A2", pin3: "B1", pin4: "B2",
})

/** Tag-Connect TC2050-IDC footprint (a cable, not a part: not placed). */
export const Tc2050 = chip(tc2050Fp, undefined, {
  pin1: "VCC", pin2: "TMS", pin3: "GND1", pin4: "TCK", pin5: "GND2",
  pin6: "TDO", pin8: "TDI", pin10: "RST",
})

/** M3 mounting hole with a plated pad. */
export const MountingHole = chip(holeFp, undefined, { pin1: "contact" })
