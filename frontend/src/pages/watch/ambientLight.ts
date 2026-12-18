import { contrastRatio, type Rgb } from "../../utils/contrast";

/**
 * How the lit picture is laid over the page: its opacity, and the brightness
 * it is capped at first. Text sits over the light right under the theater
 * player, so even a white frame must leave muted text at 3:1 and body text at
 * 4.5:1 on the default page (ambientLight.test.ts checks this).
 */
export const AMBIENT_OPACITY = 0.5;
export const AMBIENT_BRIGHTNESS = 0.4;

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
