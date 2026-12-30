import { useEffect, useId, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { button } from "../../components/buttons";
import { useToast } from "../../context/ToastContext";
import { addressesOf } from "../../offline/limits";
import { queryKeys } from "../../queries/keys";
import type { AllowedChannel, ParentalLimits, UserAccount } from "../../types";
import { Toggle } from "../settings/ui";

/** What makes two rows one channel: an address, however it is written, or the
 *  name of one that has none. */
function keysOf(c: AllowedChannel): string[] {
  const addresses = addressesOf(c);
  return addresses.length > 0
    ? addresses
    : [(c.name ?? "").trim().toLowerCase()];
}
const isIn = (keys: ReadonlySet<string>, c: AllowedChannel) =>
  keysOf(c).some((key) => keys.has(key));

/**
 * Parental controls for one member: when on, they see and play only the
 * chosen channels (the server enforces it everywhere), cannot search YouTube,
 * and keep only offline saving of what they may watch. Comments and links to
 * YouTube can be hidden from them too.
 */
export default function ParentalControls({
  user,
  onChanged,
  onUnsaved,
}: {
  user: UserAccount;
  onChanged: () => Promise<void>;
  /** Whether there are changes to lose, for what closes the panel to ask. */
  onUnsaved: (unsaved: boolean) => void;
}) {
  const { showToast, showError } = useToast();
  // The library's, and those anybody here is subscribed to.
  const channels = useQuery({
    queryKey: queryKeys.channels.list("subscribed", undefined),
    queryFn: ({ signal }) => api.listChannels({ subscribed: true, signal }),
    staleTime: 0,
  }).data;
  /** In force: the switch alone changes nothing until the list is saved. */
  const limited = user.allowed_channels != null;
  const [turningOn, setTurningOn] = useState(false);
  const on = limited || turningOn;
  // Off, it offers the channels chosen last time.
  const [picked, setPicked] = useState<AllowedChannel[]>(
    user.allowed_channels ?? user.last_allowed_channels ?? []
  );
  // Never chosen: both start on for a member being limited now, while one who
  // already was keeps seeing them until somebody chooses.
  const savedComments = user.hide_comments ?? !limited;
  const savedYoutube = user.hide_youtube_links ?? !limited;
  const [pickedComments, setHideComments] = useState<boolean | null>(null);
  const [pickedYoutube, setHideYoutube] = useState<boolean | null>(null);
  const hideComments = pickedComments ?? savedComments;
  const hideYoutube = pickedYoutube ?? savedYoutube;
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();

  // The channels this server knows, plus any chosen one it no longer does.
  const options = useMemo(() => {
    const list: AllowedChannel[] = (channels ?? [])
      .map((c) => ({ url: c.channel_url ?? null, name: c.channel }))
      .sort((a, b) => a.name.localeCompare(b.name));
    const known = new Set(list.flatMap(keysOf));
    return [...list, ...picked.filter((c) => !isIn(known, c))];
  }, [channels, picked]);
  const chosen = new Set(picked.flatMap(keysOf));
  const saved = user.allowed_channels ?? [];
  const savedKeys = new Set(saved.flatMap(keysOf));
  const channelsChanged =
    saved.some((c) => !isIn(chosen, c)) ||
    picked.some((c) => !isIn(savedKeys, c));
  const unsaved =
    on &&
    (!limited ||
      channelsChanged ||
      hideComments !== savedComments ||
      hideYoutube !== savedYoutube);
  useEffect(() => {
    onUnsaved(unsaved);
    return () => onUnsaved(false);
  }, [unsaved, onUnsaved]);
  const q = filter.trim().toLowerCase();
  const shown = q
    ? options.filter((c) => (c.name ?? c.url ?? "").toLowerCase().includes(q))
    : options;

  const save = async (limits: ParentalLimits, done: string) => {
    setBusy(true);
    try {
      await api.setAllowedChannels(user.id, limits);
      showToast(done);
      await onChanged();
    } catch (err) {
      showError(err instanceof Error ? err.message : "Could not save");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section
      aria-label={`Parental controls for ${user.username}`}
      data-horde="parental-controls"
      className="max-w-sm space-y-4"
    >
      <div className="flex items-center justify-between gap-3">
        <h3 className="min-w-0 text-sm font-medium text-gray-200">
          Parental controls for {user.username}
        </h3>
        <Toggle
          checked={on}
          label={`Limit ${user.username} to chosen channels`}
          disabled={busy}
          onChange={() => {
            if (!limited) {
              setTurningOn(!turningOn);
              return;
            }
            setTurningOn(false);
            void save(
              { channels: null },
              `${user.username} can watch every channel again`
            );
          }}
        />
      </div>
      {on && (
        <>
          <div className="space-y-2">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3">
              <h4 id={`${id}-channels`} className="text-sm text-gray-300">
                Allowed channels
              </h4>
              <span className="text-xs text-muted">{picked.length} chosen</span>
            </div>
            <input
              type="search"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              placeholder="Search"
              aria-label="Find a channel"
              className="w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-1.5 text-sm text-gray-100 outline-hidden focus:border-accent"
            />
            <ul
              aria-labelledby={`${id}-channels`}
              className="horde-scrollbar max-h-60 space-y-0.5 overflow-y-auto rounded-lg border border-ink-700 p-1"
            >
              {shown.map((c) => {
                const checked = isIn(chosen, c);
                return (
                  <li key={c.url ?? c.name}>
                    <label className="flex cursor-pointer items-center gap-2 rounded-md px-2 py-1 text-sm text-gray-200 hover:bg-ink-800">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setPicked((prev) =>
                            checked
                              ? prev.filter((p) => !isIn(new Set(keysOf(c)), p))
                              : [...prev, c]
                          )
                        }
                      />
                      <span className="truncate">{c.name ?? c.url}</span>
                    </label>
                  </li>
                );
              })}
              {shown.length === 0 && (
                <li className="px-2 py-1 text-xs text-muted">
                  No channel here matches. Subscribe to it first.
                </li>
              )}
            </ul>
          </div>
          <div
            role="group"
            aria-labelledby={`${id}-hide`}
            className="space-y-2"
          >
            <h4 id={`${id}-hide`} className="text-sm text-gray-300">
              Hide
            </h4>
            <HideRow
              title="Comments and live chat"
              checked={hideComments}
              disabled={busy}
              onChange={setHideComments}
            />
            <HideRow
              title="Links to YouTube"
              checked={hideYoutube}
              disabled={busy}
              onChange={setHideYoutube}
            />
          </div>
          <button
            type="button"
            // Gray with nothing to save, not a dimmed accent.
            className={button(unsaved ? "primary" : "secondary", "sm")}
            disabled={busy || !unsaved}
            onClick={() =>
              void save(
                {
                  channels: picked,
                  hide_comments: hideComments,
                  hide_youtube_links: hideYoutube,
                },
                limited && !channelsChanged
                  ? `Saved ${user.username}`
                  : `${user.username} can watch ${picked.length} ${
                      picked.length === 1 ? "channel" : "channels"
                    }`
              )
            }
          >
            Save now
          </button>
        </>
      )}
    </section>
  );
}

function HideRow({
  title,
  checked,
  disabled,
  onChange,
}: {
  title: string;
  checked: boolean;
  disabled: boolean;
  onChange: (hide: boolean) => void;
}) {
  return (
    <label className="flex cursor-pointer items-center justify-between gap-3 text-sm text-gray-200">
      <span className="min-w-0">{title}</span>
      <Toggle
        checked={checked}
        label={`Hide ${title.charAt(0).toLowerCase()}${title.slice(1)}`}
        disabled={disabled}
        onChange={() => onChange(!checked)}
      />
    </label>
  );
}
