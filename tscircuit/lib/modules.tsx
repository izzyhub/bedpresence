// Functional blocks, mirroring the atopile modules (esp32-s3, ams1117-33,
// usb-connectors, DigiPot, ...). Each takes the reference designators of its
// parts (so the port keeps the reference board's R1..R11/C1..C14/U1..U7) and
// the nets it hooks up to.
import {
  Ams1117_33,
  Capacitor,
  Decoupling,
  Esp32S3Wroom1,
  KhTypeC16p,
  Mcp41010,
  Resistor,
  ScrewTerminal2,
  SkrpaceButton,
} from "./parts"

type Rail = { vcc: string; gnd: string }

/** USB-C sink: VBUS out, 5.1k Rd on both CC pins, D+/D- on both rows. */
export const UsbC = (p: {
  refs: { conn: string; cc1: string; cc2: string }
  power: Rail
  dp: string
  dm: string
}) => (
  <>
    <KhTypeC16p
      name={p.refs.conn}
      connections={{
        VBUS_A4: p.power.vcc, VBUS_A9: p.power.vcc, VBUS_B4: p.power.vcc, VBUS_B9: p.power.vcc,
        GND_A1: p.power.gnd, GND_A12: p.power.gnd, GND_B1: p.power.gnd, GND_B12: p.power.gnd,
        SHIELD1: p.power.gnd, SHIELD2: p.power.gnd, SHIELD3: p.power.gnd, SHIELD4: p.power.gnd,
        DP1: p.dp, DP2: p.dp, DN1: p.dm, DN2: p.dm,
      }}
    />
    {/* USB-C Rd must be 5.1k +/-10%. */}
    <Resistor name={p.refs.cc1} resistance="5.1k" connections={{ pin1: `${p.refs.conn}.CC1`, pin2: p.power.gnd }} />
    <Resistor name={p.refs.cc2} resistance="5.1k" connections={{ pin1: `${p.refs.conn}.CC2`, pin2: p.power.gnd }} />
  </>
)

/** AMS1117-3.3 with its input cap and the >=22uF output cap it needs to be stable. */
export const Ldo3v3 = (p: {
  refs: { ic: string; cin: string; cout: string }
  vin: string
  vout: string
  gnd: string
}) => (
  <>
    <Ams1117_33 name={p.refs.ic} connections={{ VIN: p.vin, VOUT: p.vout, VOUT_TAB: p.vout, GND: p.gnd }} />
    <Decoupling name={p.refs.cin} capacitance="10uF" pos={p.vin} neg={p.gnd} />
    <Decoupling name={p.refs.cout} capacitance="22uF" pos={p.vout} neg={p.gnd} />
  </>
)

/**
 * ESP32-S3-WROOM-1 with decoupling and the EN circuit: 10k pullup, reset
 * button to GND, and 1uF on EN (Espressif's power-on-reset delay; also
 * debounces the button). Signal pins are wired by the caller as `<ic>.IOnn`.
 */
export const Esp32S3 = (p: {
  refs: { ic: string; cap100n: string; cap10u: [string, string]; pullup: string; button: string; enCap: string }
  power: Rail
}) => {
  const { refs, power } = p
  const en = `${refs.ic}.EN`
  return (
    <>
      <Esp32S3Wroom1
        name={refs.ic}
        connections={{ P3V3: power.vcc, GND1: power.gnd, GND2: power.gnd, GND3: power.gnd }}
      />
      <Decoupling name={refs.cap100n} capacitance="100nF" pos={power.vcc} neg={power.gnd} />
      <Decoupling name={refs.cap10u[0]} capacitance="10uF" pos={power.vcc} neg={power.gnd} />
      <Decoupling name={refs.cap10u[1]} capacitance="10uF" pos={power.vcc} neg={power.gnd} />

      <Resistor name={refs.pullup} resistance="10k" connections={{ pin1: power.vcc, pin2: en }} />
      <SkrpaceButton name={refs.button} connections={{ A1: en, A2: en, B1: power.gnd, B2: power.gnd }} />
      <Decoupling name={refs.enCap} capacitance="1uF" pos={en} neg={power.gnd} />
    </>
  )
}

export type SpiBus = { sck: string; mosi: string }

/**
 * One force-sensing-resistor channel:
 *
 *   3V3 -- [limit R] -- PA0 [MCP41010 rheostat] PB0=PW0 -- sense -- [FSR] -- GND
 *                                                           |
 *                                       ADC pin -- [1k] ----+
 *                                          |
 *                                       [100nF] -- GND
 *
 * PW0 (wiper) is tied to PB0 so the pot is a 2-terminal variable resistor.
 * The 4.02k limit resistor caps the wiper current below the MCP41010's 1mA
 * absolute max when the FSR is pressed hard. The 1k + 100nF RC filters noise
 * from the FSR leads and gives the ADC a low-impedance source. The ADC pin
 * must be on ADC1 (ADC2 stops working while Wi-Fi is on).
 */
export const FsrChannel = (p: {
  refs: { pot: string; potCap: string; limit: string; filter: string; filterCap: string; conn: string }
  power: Rail
  spi: SpiBus
  cs: string
  adc: string
}) => {
  const { refs, power } = p
  const sense = `${refs.pot}.PB0`
  return (
    <>
      <Mcp41010
        name={refs.pot}
        connections={{
          VDD: power.vcc, VSS: power.gnd,
          SCK: p.spi.sck, SI: p.spi.mosi, nCS: p.cs,
          PW0: sense,
        }}
      />
      <Decoupling name={refs.potCap} capacitance="100nF" pos={power.vcc} neg={power.gnd} />

      <Resistor name={refs.limit} resistance="4.02k" connections={{ pin1: power.vcc, pin2: `${refs.pot}.PA0` }} />
      <ScrewTerminal2 name={refs.conn} connections={{ pin1: sense, pin2: power.gnd }} />

      <Resistor name={refs.filter} resistance="1k" connections={{ pin1: sense, pin2: p.adc }} />
      <Capacitor name={refs.filterCap} capacitance="100nF" connections={{ pin1: p.adc, pin2: power.gnd }} />
    </>
  )
}
