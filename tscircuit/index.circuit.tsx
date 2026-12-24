// bedpresence, with every part where it sits on the hand-placed KiCad board
// (elec/layout/default). tscircuit's autorouter does the routing.
import { Bedpresence } from "./lib/bedpresence"
import { PlacementContext } from "./lib/placement"
import reference from "./reference-placement.json"

export default () => (
  <board width={reference.board.width} height={reference.board.height} layers={2} routeRemaining pcbStyle={{ viaPadDiameter: 0.6, viaHoleDiameter: 0.3 }}>
    <PlacementContext.Provider value={reference.parts as any}>
      <Bedpresence />
    </PlacementContext.Provider>
    {/* The WROOM-1 antenna overhangs the left edge; keep copper off the strip under it. */}
    <keepout shape="rect" pcbX={-35.25} pcbY={2.5} width={1} height={18.5} />
    <copperpour connectsTo="net.GND" layer="top" />
    <copperpour connectsTo="net.GND" layer="bottom" />
  </board>
)
