import type { NotificationKind } from "../../types";

export const KIND_LABELS: Record<NotificationKind, string> = {
  ntfy: "ntfy",
  webhook: "Webhook",
  discord: "Discord",
};

export const KIND_HINTS: Record<NotificationKind, string> = {
  ntfy: "Pick a topic nobody can guess: whoever knows it can read the messages.",
  webhook: "Sends JSON, with the access token as a bearer token.",
  discord:
    "In Discord: channel settings, Integrations, Webhooks, Copy Webhook URL.",
};

export const URL_PLACEHOLDERS: Record<NotificationKind, string> = {
  ntfy: "https://ntfy.sh",
  webhook: "https://example.com/hooks/horde",
  discord: "https://discord.com/api/webhooks/…",
};
