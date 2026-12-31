import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { BackStack } from "./backStack";
import { moveUnderBase, withBase, withoutBase } from "./basePath";
import {
  applyMotionPrefs,
  applyTheme,
  loadSettings,
} from "./hooks/useSettings";
import {
  applyCustomCss,
  applyPageId,
  suspendCustomCssFromUrl,
} from "./customCss";
import { applyUiFont } from "./fonts";
// The default UI font ships with the app, so a fresh install never asks
// Google Fonts for anything.
import "@fontsource/oxanium/400.css";
import "@fontsource/oxanium/500.css";
import "@fontsource/oxanium/600.css";
import "@fontsource/oxanium/700.css";
import "./index.css";
import { BackStackContext } from "./hooks/useBackToClose";
import { startConnectivity } from "./offline/connectivity";
import { offlineManager } from "./offline/manager";
import { registerServiceWorker } from "./offline/register";
import { startSpotlight } from "./spotlight";
import { runStorageMigrations } from "./storage";

function start() {
  runStorageMigrations();

  // Apply saved theme / motion / CSS before first paint to avoid flash.
  const bootSettings = loadSettings();
  applyTheme(bootSettings.theme, bootSettings.customColors);
  applyMotionPrefs(bootSettings);
  suspendCustomCssFromUrl();
  applyCustomCss(bootSettings.customCss, bootSettings.customCssEnabled);
  applyPageId(withoutBase(window.location.pathname));
  void applyUiFont({
    uiFont: bootSettings.uiFont,
    customFonts: bootSettings.customFonts,
  });

  startConnectivity();
  startSpotlight();
  void offlineManager.init();
  registerServiceWorker();

  const backStack = new BackStack(window);

  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      {/* React Router 7 wraps location updates in startTransition by default,
        so state set alongside a navigate() (setup finishing, the mini player,
        dialog focus) renders against the old URL first. Keep the v6
        behaviour: the location updates in the same render as that state. */}
      <BrowserRouter
        basename={withBase("/")}
        window={backStack.window}
        useTransitions={false}
      >
        <BackStackContext value={backStack}>
          <App />
        </BackStackContext>
      </BrowserRouter>
    </React.StrictMode>
  );
}

// Opened past its base path, the browser is on its way to it.
if (!moveUnderBase()) start();
