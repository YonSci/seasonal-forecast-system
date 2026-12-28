// Legend classes of a layer, from the breaks and colours in metadata.json.
// A value v falls in class i when breaks[i-1] <= v < breaks[i], as the
// pipeline colours it (numpy searchsorted, side "right").

import type { Layer } from "./types";

export type LegendClass = {
  colour: string;
  low: number | null; // null: open below
  high: number | null; // null: open above
};

export function legendClasses(layer: Layer): LegendClass[] {
  const { breaks, colours } = layer;
  if (colours.length !== breaks.length + 1) {
    throw new Error("a layer needs one colour more than it has breaks");
  }
  return colours.map((colour, i) => ({
    colour,
    low: i === 0 ? null : breaks[i - 1],
    high: i === breaks.length ? null : breaks[i],
  }));
}

/** The value as the legend shows it: probabilities in percent. */
export function displayValue(value: number, units: string): number {
  return units === "probability" ? Math.round(value * 100) : value;
}
