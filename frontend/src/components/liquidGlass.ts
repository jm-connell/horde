/**
 * Liquid glass: a displacement map that makes a rounded box of glass bend
 * what is behind it, used through an SVG `feDisplacementMap` as the box's
 * `backdrop-filter`. Only Chromium applies an SVG filter there (WebKit and
 * Gecko drop the whole backdrop-filter), so everything else gets frosted
 * glass from CSS (`.liquid-glass` in index.css).
 */

/** Neutral channel value: no displacement. */
const NEUTRAL = 128;

/**
 * How far a point of the rim bends the light, from 1 at the edge to 0 where
 * the rim meets the flat body: the sag of a quarter-circle bevel, so the
 * bend is strongest right at the edge and eases into the body.
 */
export function rimBend(depth: number, rim: number): number {
  if (rim <= 0 || depth >= rim) return 0;
  const t = 1 - Math.max(0, depth) / rim;
  return 1 - Math.sqrt(1 - t * t);
}

/** A side of the box. A bar flush with the screen edge bends only on the
 *  sides that face the page. */
export type GlassEdge = "top" | "right" | "bottom" | "left";

const ALL_EDGES: readonly GlassEdge[] = ["top", "right", "bottom", "left"];

/**
 * RGBA pixels of the map for a `width` x `height` box with corner `radius`
 * and a bending rim `rim` wide on `edges` (all in map pixels). R and G move
 * each point toward the centre in x and y (128 is none), so the rim shows
 * what is a little further in, bent outward like the edge of a lens.
 * Rounded corners bend only when every edge does. Every pixel is opaque:
 * a canvas keeps transparent pixels as black, which would read as a full
 * bend (the element's own rounding clips the corners).
 */
export function refractionMap(
  width: number,
  height: number,
  radius: number,
  rim: number,
  edges: readonly GlassEdge[] = ALL_EDGES
): Uint8ClampedArray<ArrayBuffer> {
  const out = new Uint8ClampedArray(width * height * 4);
  const halfW = width / 2;
  const halfH = height / 2;
  const allEdges = ALL_EDGES.every((edge) => edges.includes(edge));
  const r = allEdges ? Math.max(0, Math.min(radius, halfW, halfH)) : 0;
  // Centres of the corner arcs, from the middle of the box.
  const arcX = halfW - r;
  const arcY = halfH - r;
  // Distance to a side that does not bend: never the nearest.
  const far = (edge: GlassEdge, d: number) =>
    edges.includes(edge) ? d : Infinity;

  for (let i = 0; i < out.length; i += 4) {
    out[i] = NEUTRAL;
    out[i + 1] = NEUTRAL;
    out[i + 2] = NEUTRAL;
    out[i + 3] = 255;
  }
  // Only a band along the sides (the rim, or the corner arcs where they are
  // wider) can bend; the middle stays neutral and is skipped.
  const band = Math.ceil(Math.max(rim, r));
  for (let y = 0; y < height; y++) {
    const py = y + 0.5 - halfH;
    const ay = Math.abs(py);
    const top = far("top", y + 0.5);
    const bottom = far("bottom", height - y - 0.5);
    const middleRow = y >= band && y < height - band;
    for (let x = 0; x < width; x++) {
      if (middleRow && x === band) x = Math.max(band, width - band);
      const px = x + 0.5 - halfW;
      const ax = Math.abs(px);
      const i = (y * width + x) * 4;
      // Depth inside the box and the direction toward the centre (+1
      // right/down), from the nearest bending side.
      let depth: number;
      let dx = 0;
      let dy = 0;
      if (r > 0 && ax > arcX && ay > arcY) {
        const ox = ax - arcX;
        const oy = ay - arcY;
        const len = Math.hypot(ox, oy);
        depth = r - len;
        dx = (-Math.sign(px) * ox) / len;
        dy = (-Math.sign(py) * oy) / len;
      } else {
        const left = far("left", x + 0.5);
        const right = far("right", width - x - 0.5);
        depth = Math.min(top, bottom, left, right);
        if (depth === left) dx = 1;
        else if (depth === right) dx = -1;
        else if (depth === top) dy = 1;
        else dy = -1;
      }
      if (depth <= 0) continue;
      const bend = rimBend(depth, rim) * 127;
      out[i] = NEUTRAL + dx * bend;
      out[i + 1] = NEUTRAL + dy * bend;
    }
  }
  return out;
}

/**
 * Whether this browser bends the backdrop through an SVG filter. Only Blink
 * does. Blink names itself `Chrome/` in its user agent (Edge, Opera, Samsung
 * Internet and Electron too) and has `navigator.userAgentData`, but only on
 * HTTPS or localhost: Horde is often opened over plain HTTP on the LAN, so the
 * user agent counts too. iOS browsers are all WebKit whatever their name
 * (Chrome there says `CriOS/`), and WebKit parses the CSS without applying it.
 */
export function canRefract(): boolean {
  return (
    ("userAgentData" in navigator || /\bChrome\//.test(navigator.userAgent)) &&
    typeof CSS !== "undefined" &&
    CSS.supports("backdrop-filter", "url(#a)")
  );
}
