// Optional fixed placement, keyed by reference designator.
//
// Parts look themselves up here by `name`, so the same circuit can be built
// with tscircuit's automatic placement (no provider) or with the positions of
// the hand-placed KiCad board (reference-placement.json, extracted by
// scripts/extract-placement.py).
import { createContext, useContext } from "react"

export type Placement = {
  pcbX: number
  pcbY: number
  pcbRotation: number
  layer?: "top" | "bottom"
}

export const PlacementContext = createContext<Record<string, Placement>>({})

export const usePlacement = (ref: string): Partial<Placement> =>
  useContext(PlacementContext)[ref] ?? {}
