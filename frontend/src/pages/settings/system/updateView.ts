import type { UpdateControl } from "../../../types";

export type UpdateTone = "progress" | "success" | "warning" | "error" | "muted";

export interface UpdateView {
  /** An update is waiting for or running on the host: block starting another. */
  busy: boolean;
  canCancel: boolean;
  message: string | null;
  tone: UpdateTone | null;
  /** Offer the update.sh output (collapsed). */
  showLog: boolean;
}

export const UPDATE_CONFIRM_AVAILABLE = {
  title: "Update Horde now?",
  body: "Horde will back up its database, install the release and restart. That takes a few minutes, and downloads in progress start again. If the new version doesn’t start properly, Horde automatically goes back to the current version.",
  confirmLabel: "Update now",
};

export const UPDATE_CONFIRM_RUN = {
  title: "Run the update now?",
  body: "If there is a newer release, Horde will back up its database, install it and restart. That takes a few minutes, and downloads in progress start again. If the new version doesn’t start properly, Horde automatically goes back to the current version.",
  confirmLabel: "Run update",
};

/** The desktop app has no host job to go back to the old version: it restarts to install. */
export const UPDATE_CONFIRM_AVAILABLE_DESKTOP = {
  ...UPDATE_CONFIRM_AVAILABLE,
  body: "Horde will restart to install the update. That takes a minute or two, and downloads in progress start again. If the new version doesn’t start, Horde shows how to get the previous one.",
};

export const UPDATE_CONFIRM_RUN_DESKTOP = {
  ...UPDATE_CONFIRM_RUN,
  body: "If there is a newer release, Horde will restart to install the update. That takes a minute or two, and downloads in progress start again. If the new version doesn’t start, Horde shows how to get the previous one.",
};

/** Maps the server state (plus "server not answering") to what the UI shows. */
export function describeUpdate(
  c: UpdateControl | null,
  unreachable: boolean
): UpdateView {
  const none: UpdateView = {
    busy: false,
    canCancel: false,
    message: null,
    tone: null,
    showLog: false,
  };
  if (!c) return none;
  const hasLog = (c.log_tail?.length ?? 0) > 0;
  switch (c.state) {
    case "requested":
      return {
        busy: true,
        canCancel: !unreachable,
        message: unreachable
          ? "Horde is restarting… waiting for it to come back."
          : "Waiting for the server to start the update (usually within a minute)…",
        tone: "progress",
        showLog: false,
      };
    case "running":
      return {
        busy: true,
        canCancel: false,
        message: unreachable
          ? "Horde is restarting… waiting for it to come back."
          : "Updating… This takes a few minutes. Horde will restart; this page reconnects by itself.",
        tone: "progress",
        showLog: hasLog && !unreachable,
      };
    case "updated":
      return { ...none, message: "Updated successfully.", tone: "success" };
    case "up_to_date":
      return {
        ...none,
        message: "Horde was already up to date.",
        tone: "muted",
      };
    case "rolled_back":
      return {
        ...none,
        message:
          "The new version didn’t start properly, so Horde went back to the previous version. Your library and settings are kept. You can try again later; see details or the Updating guide in the wiki.",
        tone: "warning",
        showLog: hasLog,
      };
    case "failed":
      return {
        ...none,
        message:
          "The update didn’t finish. Usually nothing was changed and Horde is still on the previous version. See the details or the Updating guide in the wiki.",
        tone: "error",
        showLog: hasLog,
      };
    case "interrupted":
      return {
        ...none,
        message:
          "The last update was interrupted (the server may have restarted). Check that Horde works, then try again.",
        tone: "warning",
        showLog: hasLog,
      };
    default:
      return none;
  }
}
