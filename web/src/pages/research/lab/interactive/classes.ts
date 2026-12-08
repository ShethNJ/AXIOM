/**
 * Colour + glyph per decision class (I2). The three hues (amber = reserve+ask, Axiom's option-reservation answer;
 * blue = ask; aqua = wait) were validated all-pairs with dataviz/scripts/validate_palette.js in light and dark mode
 * (CVD deltaE >= 12.8, normal-vision >= 19.4). "act now" / "do nothing" are the neutral greys, told apart by
 * lightness. Every cell also prints its glyph (secondary encoding) and the table view lists every value.
 */
export const CLASS_STYLE: Record<string, { fill: string; ink: string; glyph: string; label: string }> = {
  "reserve+ask": { fill: "var(--chart-accent)", ink: "var(--surface)", glyph: "R", label: "reserve + ask" },
  ask: { fill: "var(--series-1)", ink: "var(--surface)", glyph: "Q", label: "ask" },
  "ask + commit now": { fill: "var(--series-1)", ink: "var(--surface)", glyph: "Q+", label: "ask + commit now" },
  "act now": { fill: "var(--chart-neutral)", ink: "var(--surface)", glyph: "A", label: "act now" },
  "do nothing": { fill: "var(--chart-bar-muted)", ink: "var(--fg)", glyph: "0", label: "do nothing" },
  wait: { fill: "var(--series-3)", ink: "var(--surface)", glyph: "W", label: "wait" },
  "wait + commit now": { fill: "var(--series-3)", ink: "var(--surface)", glyph: "W+", label: "wait + commit now" },
  "reserve+wait": { fill: "var(--series-3)", ink: "var(--surface)", glyph: "RW", label: "reserve + wait" },
};

export const UNKNOWN_CLASS = { fill: "var(--fg-subtle)", ink: "var(--surface)", glyph: "?", label: "other" };

export const classStyle = (c: string) => CLASS_STYLE[c] ?? { ...UNKNOWN_CLASS, label: c };
