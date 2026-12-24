// bedpresence with tscircuit choosing placement as well as routing.
// Evaluation only: on tscircuit 0.0.3388 the autoplacer overlaps footprints and
// puts parts off the board, so the build skips routing (see PORT_NOTES.md).
import { Bedpresence } from "./lib/bedpresence"

export default () => (
  <board width="71.5mm" height="75.5mm" layers={2} routeRemaining pcbStyle={{ viaPadDiameter: 0.6, viaHoleDiameter: 0.3 }}>
    <Bedpresence />
    <copperpour connectsTo="net.GND" layer="top" />
    <copperpour connectsTo="net.GND" layer="bottom" />
  </board>
)
