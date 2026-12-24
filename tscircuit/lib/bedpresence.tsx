// Top level: the bedpresence board (atopile: elec/src/bedpresence.ato).
import { Esp32S3, FsrChannel, Ldo3v3, UsbC } from "./modules"
import { MountingHole, Tc2050 } from "./parts"

const V5 = "net.V5"
const V3V3 = "net.V3V3"
const GND = "net.GND"
const power3v3 = { vcc: V3V3, gnd: GND }

const MCU = "U7"
const io = (pin: string) => `${MCU}.${pin}`

// Shared SPI bus to the four digipots (write-only: no MISO).
const spi = { sck: io("IO12"), mosi: io("IO13") }

// One row per FSR channel: chip select, ADC1 input, and the parts' designators.
const channels = [
  { cs: "IO11", adc: "IO1", pot: "U1", potCap: "C6", limit: "R8", filter: "R4", filterCap: "C10", conn: "P1" },
  { cs: "IO15", adc: "IO2", pot: "U2", potCap: "C7", limit: "R9", filter: "R5", filterCap: "C11", conn: "P2" },
  { cs: "IO16", adc: "IO4", pot: "U3", potCap: "C8", limit: "R10", filter: "R6", filterCap: "C12", conn: "P3" },
  { cs: "IO17", adc: "IO5", pot: "U4", potCap: "C9", limit: "R11", filter: "R7", filterCap: "C13", conn: "P4" },
]

export const Bedpresence = () => (
  <>
    <UsbC refs={{ conn: "USB1", cc1: "R2", cc2: "R3" }} power={{ vcc: V5, gnd: GND }} dp={io("IO20")} dm={io("IO19")} />
    <Ldo3v3 refs={{ ic: "U6", cin: "C1", cout: "C2" }} vin={V5} vout={V3V3} gnd={GND} />

    <Esp32S3
      refs={{ ic: MCU, cap100n: "C5", cap10u: ["C3", "C4"], pullup: "R1", button: "SW1", enCap: "C14" }}
      power={power3v3}
    />

    {/* JTAG. Pin 1 is the probe's target reference: 3V3, the ESP32's logic level. */}
    <Tc2050
      name="U5"
      connections={{
        VCC: V3V3, GND1: GND, GND2: GND,
        TCK: io("IO39"), TDO: io("IO40"), TDI: io("IO41"), TMS: io("IO42"),
      }}
    />

    {channels.map(({ cs, adc, ...refs }) => (
      <FsrChannel key={refs.pot} refs={refs} power={power3v3} spi={spi} cs={io(cs)} adc={io(adc)} />
    ))}

    {["H1", "H2", "H3", "H4"].map((name) => (
      <MountingHole key={name} name={name} connections={{ contact: GND }} />
    ))}
  </>
)
