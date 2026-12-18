/*
 * Adapted from Magic UI (MIT) — https://github.com/magicuidesign/magicui —
 * Copyright (c) the Magic UI authors
 *
 * apps/www/registry/magicui/progressive-blur.tsx at commit a45689e
 * (2025-09-24), the copy the registry serves. Changes: plain template
 * strings instead of `cn`; no "use client"; each layer's mask steps by
 * 100% / the number of blur levels instead of upstream's fixed 12.5% (which
 * assumes eight levels), so two or three layers still cover the whole band;
 * no built-in z-10 (the caller sets the stacking, so a bar drawn after it
 * stays on top); the unused `children` prop is gone.
 */

export interface ProgressiveBlurProps {
  className?: string;
  height?: string;
  position?: "top" | "bottom" | "both";
  blurLevels?: number[];
}

/**
 * Stacked `backdrop-filter` layers, each masked to a band, so what is behind
 * blurs more toward the `position` edge. Every layer is a compositing cost:
 * keep `blurLevels` short on phones.
 */
export function ProgressiveBlur({
  className = "",
  height = "30%",
  position = "bottom",
  blurLevels = [0.5, 1, 2, 4, 8, 16, 32, 64],
}: ProgressiveBlurProps) {
  const step = 100 / blurLevels.length;
  const direction = position === "top" ? "to top" : "to bottom";

  // Each layer fades in over one step and holds for the next, then fades out
  // as the next layer takes over; the last holds to the edge.
  const mask = (index: number) => {
    if (position === "both")
      return "linear-gradient(rgba(0,0,0,0) 0%, rgba(0,0,0,1) 5%, rgba(0,0,0,1) 95%, rgba(0,0,0,0) 100%)";
    if (index === blurLevels.length - 1)
      return `linear-gradient(${direction}, rgba(0,0,0,0) ${index * step}%, rgba(0,0,0,1) 100%)`;
    return `linear-gradient(${direction}, rgba(0,0,0,0) ${index * step}%, rgba(0,0,0,1) ${(index + 1) * step}%, rgba(0,0,0,1) ${(index + 2) * step}%, rgba(0,0,0,0) ${(index + 3) * step}%)`;
  };

  return (
    <div
      className={`gradient-blur pointer-events-none absolute inset-x-0 ${className} ${
        position === "top"
          ? "top-0"
          : position === "bottom"
            ? "bottom-0"
            : "inset-y-0"
      }`}
      style={{ height: position === "both" ? "100%" : height }}
    >
      {blurLevels.map((blur, index) => (
        <div
          key={index}
          className="absolute inset-0"
          style={{
            zIndex: index + 1,
            backdropFilter: `blur(${blur}px)`,
            WebkitBackdropFilter: `blur(${blur}px)`,
            maskImage: mask(index),
            WebkitMaskImage: mask(index),
          }}
        />
      ))}
    </div>
  );
}
