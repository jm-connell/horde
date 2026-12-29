/** WCAG 2.x relative luminance / contrast helpers (sRGB, 0-255 channels). */

export type Rgb = [number, number, number];

export function relativeLuminance([r, g, b]: Rgb): number {
  const lin = (v: number) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

export function contrastRatio(a: Rgb, b: Rgb): number {
  const [hi, lo] = [relativeLuminance(a), relativeLuminance(b)].sort(
    (x, y) => y - x
  );
  return (hi + 0.05) / (lo + 0.05);
}

/**
 * Muted-text colour for a custom theme: the smallest step from `base`
 * towards `toward` (by default black or white, whichever contrasts more with
 * the first surface) that reaches `min` against every given surface.
 */
export function mutedTextFor(
  surfaces: readonly Rgb[],
  base: Rgb,
  min = 4.6,
  toward?: Rgb
): Rgb {
  const white: Rgb = [255, 255, 255];
  const black: Rgb = [0, 0, 0];
  const target =
    toward ??
    (contrastRatio(white, surfaces[0]) >= contrastRatio(black, surfaces[0])
      ? white
      : black);
  for (let step = 0; step <= 100; step += 1) {
    const t = step / 100;
    const c = base.map((v, i) => Math.round(v + (target[i] - v) * t)) as Rgb;
    if (surfaces.every((s) => contrastRatio(c, s) >= min)) return c;
  }
  return target;
}

function mix(a: Rgb, b: Rgb, t: number): Rgb {
  return a.map((v, i) => Math.round(v + (b[i] - v) * t)) as Rgb;
}

/**
 * Status text colour (danger / warning / success) for a custom theme: the
 * smallest step from `base` towards white (`lighten`, dark themes) or black
 * that reaches `min` on every text surface and on the colour's own 15% tint
 * over each of them. Mid-grey backgrounds cannot keep the hue at AA; there
 * it ends near white or black, like muted text.
 */
export function statusTextFor(
  surfaces: readonly Rgb[],
  base: Rgb,
  lighten: boolean,
  min = 4.6
): Rgb {
  const target: Rgb = lighten ? [255, 255, 255] : [0, 0, 0];
  for (let step = 0; step <= 100; step += 1) {
    const c = mix(base, target, step / 100);
    const ok = surfaces.every(
      (x) =>
        contrastRatio(c, x) >= min && contrastRatio(c, mix(x, c, 0.15)) >= min
    );
    if (ok) return c;
  }
  return target;
}
