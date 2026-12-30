import { useEffect, useLayoutEffect, useState } from "react";
import {
  applyMotionPrefs,
  applyTheme,
  loadSettings,
  useSettings,
} from "../../hooks/useSettings";
import {
  imageIdOf,
  loadLoginLook,
  loadLoginLookImage,
  lookOf,
  saveLoginLook,
  syncLoginLookImage,
  type LoginLook,
} from "../../hooks/settings/loginLook";
import { BackgroundLayer } from "../BackgroundEffect";

/**
 * While an account is signed in (its preferences loaded): keep this browser's
 * sign-in page dressed in that account's look, as it changes, so the page
 * shows it after signing out or when the session runs out.
 */
export function KeepLoginLook() {
  const [settings] = useSettings();
  const look = lookOf(settings);
  const key = JSON.stringify(look);
  const imageId = imageIdOf(look);
  useEffect(() => {
    saveLoginLook(JSON.parse(key) as LoginLook);
  }, [key]);
  // Only when the image changes: moving a slider must not fetch it again.
  useEffect(() => {
    const saved = loadLoginLook();
    if (!saved) return;
    void syncLoginLookImage(saved).catch((err: unknown) =>
      console.debug("could not keep the sign-in page's background image", err)
    );
  }, [imageId]);
  return null;
}

/**
 * On the sign-in page: the theme, sizes, panels and background of the last account
 * signed in on this browser. Nothing when there is none (the default look).
 * It only paints the page: nothing here is saved as anyone's preferences.
 */
export function LastUserLook() {
  const [look] = useState(loadLoginLook);
  const [imageUrl, setImageUrl] = useState<string | null>(null);

  useLayoutEffect(() => {
    if (!look) return;
    applyTheme(look.theme, look.customColors);
    applyMotionPrefs({ ...loadSettings(), ...look });
    return () => {
      // Signed in without a reload: back to this browser's own preferences.
      const settings = loadSettings();
      applyTheme(settings.theme, settings.customColors);
      applyMotionPrefs(settings);
    };
  }, [look]);

  const imageId =
    look?.backgroundEffect === "custom-image" ? look.customBackgroundId : null;
  useEffect(() => {
    if (!imageId) return;
    let active = true;
    let url: string | null = null;
    loadLoginLookImage(imageId)
      .then((blob) => {
        if (!active || !blob) return;
        url = URL.createObjectURL(blob);
        setImageUrl(url);
      })
      .catch(() => undefined);
    return () => {
      active = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [imageId]);

  if (!look) return null;
  return <BackgroundLayer look={look} imageUrl={imageUrl} />;
}
