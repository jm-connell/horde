import {
  contrastRatio,
  mutedTextFor,
  statusTextFor,
} from "../../utils/contrast";
import { CARD_SIZE, FONT_SIZE_SCALE, PANEL_BLUR_MAX_PX } from "./defaults";
import type { CustomColors, Settings, Theme } from "./types";

const THEME_CSS_VARS = [
  "--ink-950",
  "--ink-900",
  "--ink-800",
  "--ink-700",
  "--ink-600",
  "--accent",
  "--accent-soft",
  "--accent-deep",
  "--text-strong",
  "--text-muted",
  "--accent-text",
  "--video-accent",
  "--on-accent",
  "--danger",
  "--warning",
  "--success",
] as const;

export type Rgb = [number, number, number];

function parseHex(hex: string): Rgb {
  const raw = hex.replace("#", "");
  const value =
    raw.length === 3
      ? raw
          .split("")
          .map((c) => c + c)
          .join("")
      : raw;
  return [
    parseInt(value.slice(0, 2), 16),
    parseInt(value.slice(2, 4), 16),
    parseInt(value.slice(4, 6), 16),
  ];
}

function rgbString([r, g, b]: Rgb): string {
  return `${r} ${g} ${b}`;
}

function mixRgb(a: Rgb, b: Rgb, t: number): Rgb {
  return [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ];
}

function clearCustomThemeVars(): void {
  const root = document.documentElement;
  for (const prop of THEME_CSS_VARS) {
    root.style.removeProperty(prop);
  }
  delete root.dataset.customLight;
}

function applyCustomColors(colors: CustomColors): void {
  const root = document.documentElement;
  const bg = parseHex(colors.background);
  const accent = parseHex(colors.accent);
  const white: Rgb = [255, 255, 255];
  const black: Rgb = [0, 0, 0];

  // Dark text reads better on this background: a light theme.
  const light = contrastRatio(black, bg) > contrastRatio(white, bg);
  // ink-900 to ink-600: panels, raised controls, borders. On a dark page each
  // step is lighter. On a light one that would leave no edges to see, so, as
  // in the built-in light themes, panels are lighter and the rest darker
  // (unless the page is so grey that text would hardly read on darker steps).
  const steps =
    light && contrastRatio(black, mixRgb(bg, black, 0.12)) >= 7
      ? [
          mixRgb(bg, white, 0.4),
          mixRgb(bg, black, 0.05),
          mixRgb(bg, black, 0.12),
          mixRgb(bg, black, 0.35),
        ]
      : [0.08, 0.14, 0.22, 0.35].map((t) => mixRgb(bg, white, t));
  const surfaces = [bg, ...steps.slice(0, 3)];
  if (light) {
    // index.css turns the grey text dark under this attribute.
    root.dataset.customLight = "";
    root.style.setProperty(
      "--text-strong",
      rgbString(mutedTextFor(surfaces, [15, 23, 42]))
    );
    root.style.setProperty(
      "--video-accent",
      rgbString(mutedTextFor([black], accent))
    );
  } else {
    delete root.dataset.customLight;
    root.style.removeProperty("--text-strong");
    root.style.removeProperty("--video-accent");
  }
  // Secondary text that stays AA-legible on whatever background was picked.
  root.style.setProperty(
    "--text-muted",
    rgbString(mutedTextFor(surfaces, surfaces[3]))
  );
  // Accent as text colour, adjusted to stay readable on the chosen surfaces.
  root.style.setProperty(
    "--accent-text",
    rgbString(
      mutedTextFor(
        [
          ...surfaces,
          // On its own tint too (selected rows). A light page's tint is
          // darker than its panels'.
          ...(light ? surfaces : [surfaces[1], surfaces[3]]).map((s) =>
            mixRgb(s, accent, 0.15)
          ),
        ],
        accent
      )
    )
  );
  // Status colours (red, amber, emerald 400), lightened on dark backgrounds
  // and darkened on light ones until they read on the surfaces text sits on
  // (page, panel, raised) and on their own tinted panels.
  const statusBases: [string, Rgb][] = [
    ["--danger", [248, 113, 113]],
    ["--warning", [251, 191, 36]],
    ["--success", [52, 211, 153]],
  ];
  for (const [prop, base] of statusBases) {
    root.style.setProperty(
      prop,
      rgbString(statusTextFor(surfaces.slice(0, 3), base, !light))
    );
  }
  root.style.setProperty("--ink-950", rgbString(bg));
  root.style.setProperty("--ink-900", rgbString(steps[0]));
  root.style.setProperty("--ink-800", rgbString(steps[1]));
  root.style.setProperty("--ink-700", rgbString(steps[2]));
  root.style.setProperty("--ink-600", rgbString(steps[3]));
  root.style.setProperty("--accent", rgbString(accent));
  root.style.setProperty(
    "--accent-soft",
    rgbString(mixRgb(accent, white, 0.35))
  );
  root.style.setProperty(
    "--accent-deep",
    rgbString(mixRgb(accent, black, 0.25))
  );
  // Text on accent fills: the page color when it reads on the accent (dark
  // backgrounds), otherwise whichever of near-black or white reads better.
  const ink: Rgb = [15, 23, 42];
  const onAccent =
    contrastRatio(bg, accent) >= 4.5
      ? bg
      : contrastRatio(ink, accent) >= contrastRatio(white, accent)
        ? ink
        : white;
  root.style.setProperty("--on-accent", rgbString(onAccent));
}

export function applyMotionPrefs(settings: Settings): void {
  const root = document.documentElement;
  const reduced =
    typeof window !== "undefined" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  root.dataset.navIndicator = reduced ? "none" : settings.navIndicator;
  root.dataset.hoverMotion = reduced ? "off" : settings.hoverMotion;
  root.dataset.buttonPress = reduced ? "off" : "on";
  // Fades stay under reduced motion: index.css turns the card rise into a
  // plain fade there, and page and thumbnail fades are opacity only.
  root.dataset.pageFade = "on";
  const s = settings.translucentPanelStrength;
  const b = settings.translucentPanelBlur;
  // 0% transparency keeps Tailwind fills; any amount above enables the sliders.
  root.dataset.translucentPanels = s > 0 ? "on" : "off";
  root.dataset.panelLegibility =
    s > 0 && settings.translucentPanelLegibility ? "on" : "off";
  // Strength → panel fill alpha (lower = more see-through). Blur is independent.
  const fill = (1 - s * 0.95).toFixed(3); // 0→1.00, 0.5→0.525, 1→0.05
  const headerFill = (1 - s * 0.88).toFixed(3); // 0→1.00, 0.5→0.56, 1→0.12
  const blurPx = Math.round(Math.min(1, Math.max(0, b)) * PANEL_BLUR_MAX_PX);
  const tintOn =
    settings.translucentPanelTintEnabled &&
    settings.translucentPanelTintStrength > 0;
  root.dataset.panelTint = tintOn ? "on" : "off";
  root.dataset.liquidGlass = settings.liquidGlass ? "on" : "off";
  const tintMix = Math.round(
    Math.min(1, Math.max(0, settings.translucentPanelTintStrength)) * 100
  );
  root.style.setProperty("--ui-panel-alpha", fill);
  root.style.setProperty("--ui-panel-header-alpha", headerFill);
  root.style.setProperty("--ui-panel-blur", `${blurPx}px`);
  root.style.setProperty(
    "--ui-panel-tint",
    rgbString(parseHex(settings.translucentPanelTint))
  );
  root.style.setProperty("--ui-panel-tint-mix", `${tintMix}%`);

  const scale = FONT_SIZE_SCALE[settings.fontSize] ?? 1;
  root.style.fontSize = `${16 * scale}px`;
  root.style.setProperty(
    "--ui-text-scale",
    String(FONT_SIZE_SCALE[settings.textSize] ?? 1)
  );
  const card = CARD_SIZE[settings.cardSize] ?? CARD_SIZE.medium;
  root.style.setProperty("--video-card-scale", String(card.scale));
  root.style.setProperty("--video-grid-extra", String(card.columns));
}

export function applyTheme(theme: Theme, customColors?: CustomColors): void {
  const root = document.documentElement;

  if (theme === "custom" && customColors) {
    root.setAttribute("data-theme", "custom");
    applyCustomColors(customColors);
  } else {
    clearCustomThemeVars();
    if (theme === "default") {
      root.removeAttribute("data-theme");
    } else {
      root.setAttribute("data-theme", theme);
    }
  }
  syncThemeColor(root);
}

/** Paint the phone status bar / PWA title bar in the theme's page background
 *  instead of index.html's fixed default-theme color. */
function syncThemeColor(root: HTMLElement): void {
  const meta = document.querySelector<HTMLMetaElement>(
    'meta[name="theme-color"]'
  );
  const ink = getComputedStyle(root).getPropertyValue("--ink-950").trim();
  if (meta && ink) meta.content = `rgb(${ink})`;
}
