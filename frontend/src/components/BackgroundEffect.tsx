import { useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import {
  SHADER_FAILED,
  createBackgroundEffect,
  setFlowingGradientPresetGetter,
} from "../effects";
import { effectOptions } from "../effects/controls";
import { parseHexColor, type EffectController } from "../effects/shared";
import {
  useSettings,
  type BackgroundEffect as EffectId,
  type Settings,
} from "../hooks/useSettings";
import { withBase } from "../basePath";

function prefersReducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

interface NetworkInformationLike extends EventTarget {
  saveData?: boolean;
}

function navigatorConnection(): NetworkInformationLike | null {
  return (
    (navigator as Navigator & { connection?: NetworkInformationLike })
      .connection ?? null
  );
}

/** The user asked the browser to save data: skip decorative animation. */
function dataSaverOn(): boolean {
  return navigatorConnection()?.saveData === true;
}

function hexToRgb(hex: string): string {
  const h = hex.replace("#", "");
  const full =
    h.length === 3
      ? h
          .split("")
          .map((c) => c + c)
          .join("")
      : h;
  const r = parseInt(full.slice(0, 2), 16);
  const g = parseInt(full.slice(2, 4), 16);
  const b = parseInt(full.slice(4, 6), 16);
  return `${r} ${g} ${b}`;
}

/** The settings the background layer draws from. */
export type BackgroundLook = Pick<
  Settings,
  | "backgroundEffect"
  | "backgroundOpacity"
  | "backgroundEffectSpeed"
  | "backgroundEffectSize"
  | "backgroundEffectColorMode"
  | "backgroundEffectColor"
  | "backgroundEffectOptions"
  | "flowingGradientPreset"
  | "customBackgroundMime"
  | "customBackgroundBlur"
  | "customBackgroundTint"
  | "customBackgroundTintOpacity"
  | "pauseBackgroundWhileWatching"
>;

/** The signed-in user's background. */
export default function BackgroundEffect() {
  const [settings] = useSettings();
  const id = settings.customBackgroundId;
  return (
    <BackgroundLayer
      look={settings}
      imageUrl={id ? withBase(`/api/backgrounds/${id}`) : null}
    />
  );
}

/**
 * The animated or image background behind the page, drawn from `look`.
 * `imageUrl` is the custom image; a custom-image look without one draws
 * nothing.
 */
export function BackgroundLayer({
  look,
  imageUrl,
}: {
  look: BackgroundLook;
  imageUrl: string | null;
}) {
  const location = useLocation();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const controllerRef = useRef<EffectController | null>(null);
  const [reducedMotion, setReducedMotion] = useState(prefersReducedMotion);
  const [playerFullscreen, setPlayerFullscreen] = useState(false);
  const [videoPlaying, setVideoPlaying] = useState(false);
  const [playerCovering, setPlayerCovering] = useState(false);
  const [saveData, setSaveData] = useState(dataSaverOn);
  // A shader effect whose WebGL start failed after it had claimed the canvas:
  // its 2D stand-in runs instead, on a fresh canvas (see the key below).
  const [shaderFailed, setShaderFailed] = useState<EffectId | null>(null);

  const effect = look.backgroundEffect;
  const shaders = shaderFailed !== effect;
  const opacity = look.backgroundOpacity;
  const speed = look.backgroundEffectSpeed;
  const size = look.backgroundEffectSize;
  const colorMode = look.backgroundEffectColorMode;
  const customColor = look.backgroundEffectColor;
  // This effect's own sliders (rain angle, snowfall wind, ...).
  const options = useMemo(
    () =>
      effect === "none" || effect === "custom-image"
        ? {}
        : effectOptions(effect, look.backgroundEffectOptions[effect]),
    [effect, look.backgroundEffectOptions]
  );
  const pauseWhileWatching = look.pauseBackgroundWhileWatching;
  const onWatchPage = location.pathname.startsWith("/watch/");
  // A full-size player that is playing makes the effect pure overhead.
  // Fullscreen and playing fit-window mode always pause (the effect is hidden
  // anyway). "Pause while watching" additionally pauses behind a playing
  // standard or theater player and on the Watch page; with it off the effect
  // keeps running.
  const shouldPause =
    playerFullscreen ||
    playerCovering ||
    (pauseWhileWatching && (videoPlaying || onWatchPage));
  const isCustom = effect === "custom-image" && !!imageUrl;
  const active =
    effect !== "none" &&
    !reducedMotion &&
    !saveData &&
    (effect !== "custom-image" || isCustom);

  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReducedMotion(mq.matches);
    onChange();
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const syncFullscreen = () => {
      setPlayerFullscreen(
        document.body.classList.contains("player-fullscreen")
      );
      setVideoPlaying(document.body.dataset.playerPlaying === "true");
      setPlayerCovering(document.body.dataset.playerCovering === "true");
    };
    syncFullscreen();
    const observer = new MutationObserver(syncFullscreen);
    observer.observe(document.body, {
      attributes: true,
      attributeFilter: ["class", "data-player-playing", "data-player-covering"],
    });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const connection = navigatorConnection();
    if (!connection) return;
    const onChange = () => setSaveData(dataSaverOn());
    connection.addEventListener?.("change", onChange);
    return () => connection.removeEventListener?.("change", onChange);
  }, []);

  useEffect(() => {
    setFlowingGradientPresetGetter(() => look.flowingGradientPreset);
    return () => setFlowingGradientPresetGetter(null);
  }, [look.flowingGradientPreset]);

  useEffect(() => {
    const canvas = canvasRef.current;
    controllerRef.current?.stop();
    controllerRef.current = null;

    if (!canvas || !active || isCustom) return;

    const controller = createBackgroundEffect(
      effect as EffectId,
      canvas,
      shaders
    );
    if (controller === SHADER_FAILED) {
      setShaderFailed(effect);
      return;
    }
    if (!controller) return;

    controller.setOpacity(opacity);
    controller.setSpeed(speed);
    controller.setSize(size);
    controller.setOptions(options);
    controller.setColor(
      colorMode === "custom" ? parseHexColor(customColor) : null
    );
    controller.setPaused(shouldPause);
    controller.start();
    controllerRef.current = controller;

    return () => {
      controller.stop();
      if (controllerRef.current === controller) {
        controllerRef.current = null;
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- opacity/speed/size/options/color/pause are pushed to the live controller by their own effects; rebuilding the canvas effect on them would restart the animation
  }, [active, effect, isCustom, look.flowingGradientPreset, shaders]);

  useEffect(() => {
    controllerRef.current?.setOpacity(opacity);
  }, [opacity]);

  useEffect(() => {
    controllerRef.current?.setSpeed(speed);
  }, [speed]);

  useEffect(() => {
    controllerRef.current?.setSize(size);
  }, [size]);

  useEffect(() => {
    controllerRef.current?.setOptions(options);
  }, [options]);

  useEffect(() => {
    controllerRef.current?.setColor(
      colorMode === "custom" ? parseHexColor(customColor) : null
    );
  }, [colorMode, customColor]);

  useEffect(() => {
    controllerRef.current?.setPaused(shouldPause);
  }, [shouldPause]);

  if (!active) return null;

  if (isCustom && imageUrl) {
    const url = imageUrl;
    const mime = look.customBackgroundMime || "";
    const isVideo = mime.includes("webm") || mime.includes("video");
    const blur = look.customBackgroundBlur;
    const tintOpacity = look.customBackgroundTintOpacity;
    const tintRgb = hexToRgb(look.customBackgroundTint);
    return (
      <div
        aria-hidden
        data-horde="background"
        className="pointer-events-none fixed inset-0 z-0 overflow-hidden"
        style={{ opacity }}
      >
        {isVideo ? (
          <video
            key={url}
            src={url}
            autoPlay
            muted
            loop
            playsInline
            className="absolute inset-0 h-full w-full object-cover"
            style={{
              filter: blur > 0 ? `blur(${blur}px)` : undefined,
              transform: "scale(1.05)",
            }}
          />
        ) : (
          <img
            decoding="async"
            key={url}
            src={url}
            alt=""
            className="absolute inset-0 h-full w-full object-cover"
            style={{
              filter: blur > 0 ? `blur(${blur}px)` : undefined,
              transform: "scale(1.05)",
            }}
          />
        )}
        <div
          className="absolute inset-0"
          style={{ backgroundColor: `rgb(${tintRgb} / ${tintOpacity})` }}
        />
      </div>
    );
  }

  return (
    <canvas
      // A new canvas for each effect: one that has had a 2D context can
      // never give a WebGL one, and a stopped WebGL effect gives its
      // context back for good. The same for a failed shader's stand-in.
      key={`${effect}:${look.flowingGradientPreset}:${shaders ? "gl" : "2d"}`}
      ref={canvasRef}
      aria-hidden
      data-horde="background"
      className="pointer-events-none fixed inset-0 z-0 h-full w-full"
    />
  );
}
