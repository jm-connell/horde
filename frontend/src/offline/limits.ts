/**
 * Parental controls for the videos saved on this device.
 *
 * The server refuses a limited account every video outside its channels, but a
 * saved copy plays without asking the server. So the device goes by the last
 * limits the server gave for the account, and by the server's own rule. Used by
 * the app and the service worker: keep it free of DOM / React.
 */
import type { AllowedChannel, Permission, Video } from "../types";
import { normalizeChannelUrl } from "../utils/followUrl";

/** The only channels an account may watch; null when it may watch any. */
export type Limits = readonly AllowedChannel[] | null;

/** What a limited account keeps of its permissions (`KEPT_PERMISSIONS`). */
const KEPT: readonly Permission[] = ["offline_download"];

/**
 * The limits of an account as the server last described it.
 *
 * An older version of Horde did not keep them on the device (`undefined`).
 * Then only an account with a permission that a limited one never has is known
 * to have none; any other may watch nothing here until the server is asked.
 */
export function limitsOf(account: {
  isAdmin: boolean;
  permissions: readonly Permission[];
  allowedChannels?: Limits;
}): Limits {
  if (account.isAdmin) return null;
  if (account.allowedChannels !== undefined) return account.allowedChannels;
  return account.permissions.some((p) => !KEPT.includes(p)) ? null : [];
}

/** A channel's addresses, normalized: the chosen one and the one found since. */
export const addressesOf = (channel: AllowedChannel): string[] =>
  [channel.url, channel.also]
    .map((url) => normalizeChannelUrl(url ?? ""))
    .filter((url) => url !== null);

const nameKey = (name: string | null | undefined) =>
  (name ?? "").trim().toLowerCase();

/**
 * Whether an account with these limits may watch a saved video: the server's
 * rule for a library video (`AllowList.allows_library` in
 * backend/app/services/parental.py; limits.cases.json holds the two together).
 * A video whose channel is not known is not allowed.
 */
export function allowsVideo(
  limits: Limits,
  video: Pick<Video, "channel" | "channel_url">
): boolean {
  if (limits === null) return true;
  const url = normalizeChannelUrl(video.channel_url ?? "");
  const name = nameKey(video.channel);
  return limits.some((c) => {
    if (url && addressesOf(c).includes(url)) return true;
    // An address decides when there is one, unless the channel is allowed by
    // its name alone.
    return name !== "" && nameKey(c.name) === name && (!url || !c.url);
  });
}
