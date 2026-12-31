import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import { useIsMobile } from "../hooks/useIsMobile";
import { useSettings } from "../hooks/useSettings";
import { canRefract, refractionMap, type GlassEdge } from "./liquidGlass";

/** Rim width and `feDisplacementMap` scale (the rim's edge shows what is
 *  half that many px further in), in CSS px: stronger on a phone. */
const PHONE = { rim: 20, bend: 48 };
const DESKTOP = { rim: 14, bend: 30 };
/** Wait for a resize (a tab's label opening) to settle before redrawing. */
const REDRAW_MS = 150;

type GlassProps = {
  /** Text to read on it (menus, dialogs, toasts): more tint and frost. */
  legible?: boolean;
  /** Its text is all on filled cards: frosted, but clearer than `legible`. */
  cards?: boolean;
  /** Sides that bend; a bar flush with the screen bends only toward the page. */
  edges?: readonly GlassEdge[];
};

/**
 * Liquid glass behind an element's contents, when the Liquid glass setting
 * is on: render it as the first child of a positioned element marked
 * `ui-glass-host` (which then drops its own fill, ring and blur; index.css).
 * The glass is a layer of its own, not the host, so menus that hang out of
 * the host still blur what is behind them.
 */
export default function LiquidGlass(props: GlassProps) {
  const [settings] = useSettings();
  return settings.liquidGlass ? <GlassLayer {...props} /> : null;
}

function GlassLayer({ legible = false, cards = false, edges }: GlassProps) {
  const ref = useRef<HTMLSpanElement>(null);
  const baseId = `liquid-glass-${useId().replace(/[^\w-]/g, "")}`;
  const [refract] = useState(canRefract);
  const { rim, bend } = useIsMobile() ? PHONE : DESKTOP;
  const [shape, setShape] = useState({ w: 0, h: 0, r: 0 });
  const [map, setMap] = useState<{ id: string; url: string } | null>(null);
  const drawn = useRef(0);
  const edgeKey = edges?.join(" ") ?? "";

  useLayoutEffect(() => {
    const el = ref.current;
    if (!refract || !el) return;
    const measure = () => {
      const next = {
        w: el.offsetWidth,
        h: el.offsetHeight,
        r: parseFloat(getComputedStyle(el).borderTopLeftRadius) || 0,
      };
      setShape((prev) =>
        prev.w === next.w && prev.h === next.h && prev.r === next.r
          ? prev
          : next
      );
    };
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [refract]);

  useEffect(() => {
    if (shape.w < 1 || shape.h < 1) return;
    let cancelled = false;
    const draw = () => {
      // One map pixel per CSS pixel on any screen: the map is smooth, and
      // feImage stretches it over the layer.
      const w = Math.round(shape.w);
      const h = Math.round(shape.h);
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const sides = edgeKey ? (edgeKey.split(" ") as GlassEdge[]) : undefined;
      const rimPx = Math.min(rim, shape.w / 2, shape.h / 2);
      ctx.putImageData(
        new ImageData(refractionMap(w, h, shape.r, rimPx, sides), w, h),
        0,
        0
      );
      // Encoded off the main thread, into an object URL that goes once a
      // newer map replaces it (below).
      canvas.toBlob((blob) => {
        if (cancelled || !blob) return;
        const url = URL.createObjectURL(blob);
        // Decoded before the filter uses it, so no frame bends by a blank
        // map (one that fails to decode is used anyway, as it would be
        // unwaited).
        const img = new Image();
        img.src = url;
        void img
          .decode()
          .catch(() => undefined)
          .then(() => {
            if (cancelled) {
              URL.revokeObjectURL(url);
              return;
            }
            // A new id per map: Chromium keeps a filter's output under its id.
            drawn.current += 1;
            setMap({ id: `${baseId}-${drawn.current}`, url });
          });
      });
    };
    // The first map at once; later ones once the size stops changing (the
    // old map stretches to fit meanwhile).
    const timer = window.setTimeout(draw, drawn.current ? REDRAW_MS : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [shape, rim, edgeKey, baseId]);

  // A map's URL is let go once the filter that read it is gone: replaced by
  // a newer map, or with the glass.
  useEffect(() => {
    if (!map) return;
    return () => URL.revokeObjectURL(map.url);
  }, [map]);

  return (
    <span
      ref={ref}
      aria-hidden
      data-refract={map ? "" : undefined}
      className={`liquid-glass pointer-events-none absolute inset-0 -z-10 rounded-[inherit] ${
        cards ? "liquid-glass-clear" : legible ? "liquid-glass-legible" : ""
      }`}
      style={
        map
          ? ({ "--liquid-glass-map": `url(#${map.id})` } as CSSProperties)
          : undefined
      }
    >
      {map && (
        <svg width="0" height="0" className="absolute">
          <filter id={map.id} colorInterpolationFilters="sRGB">
            <feImage
              href={map.url}
              x="0"
              y="0"
              width={shape.w}
              height={shape.h}
              preserveAspectRatio="none"
              result="map"
            />
            <feDisplacementMap
              in="SourceGraphic"
              in2="map"
              scale={bend}
              xChannelSelector="R"
              yChannelSelector="G"
            />
          </filter>
        </svg>
      )}
    </span>
  );
}
