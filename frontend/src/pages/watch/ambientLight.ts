import { contrastRatio, type Rgb } from "../../utils/contrast";

/**
 * Whether `--ink-950` (an "r g b" triple) is a light page, one dark text
 * reads better on: a light theme, or custom colors or CSS that make it so.
 * Ambient light would only grey such a page.
 */
export function isLightInk(raw: string): boolean {
  const rgb = raw.trim().split(/\s+/).map(Number);
  if (rgb.length !== 3 || !rgb.every(Number.isFinite)) return false;
  return (
    contrastRatio(rgb as Rgb, [0, 0, 0]) >
    contrastRatio(rgb as Rgb, [255, 255, 255])
  );
}
