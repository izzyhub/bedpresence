// bedpresence with tscircuit choosing placement as well as routing.
import { Bedpresence } from "./lib/bedpresence"

export default () => (
  <board width="71.5mm" height="75.5mm" layers={2}>
    <Bedpresence />
    <copperpour connectsTo="net.GND" layer="top" />
    <copperpour connectsTo="net.GND" layer="bottom" />
  </board>
)
