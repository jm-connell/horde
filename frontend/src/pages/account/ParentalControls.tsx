import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api";
import { useToast } from "../../context/ToastContext";
import { addressesOf } from "../../offline/limits";
import { queryKeys } from "../../queries/keys";
import type { AllowedChannel, UserAccount } from "../../types";
import { PANEL_BTN } from "../settings/constants";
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
 * and keep only offline saving of what they may watch.
 */
export default function ParentalControls({
  user,
  onChanged,
}: {
  user: UserAccount;
  onChanged: () => Promise<void>;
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
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);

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
  const changed =
    saved.some((c) => !isIn(chosen, c)) ||
    picked.some((c) => !isIn(savedKeys, c));
  const q = filter.trim().toLowerCase();
  const shown = q
    ? options.filter((c) => (c.name ?? c.url ?? "").toLowerCase().includes(q))
    : options;

  const save = async (next: AllowedChannel[] | null, done: string) => {
    setBusy(true);
    try {
      await api.setAllowedChannels(user.id, next);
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
      className="space-y-3"
    >
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-gray-200">Parental controls</p>
          <p className="text-xs text-muted">
            Only let {user.username} watch the channels chosen below. Everything
            else (other channels, YouTube search, downloads, Ask) is turned off
            for them, not just hidden.
          </p>
        </div>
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
            void save(null, `${user.username} can watch every channel again`);
          }}
        />
      </div>
      {turningOn && !limited && (
        <p className="text-xs text-warning">
          Not on yet: choose the channels below, then save.
        </p>
      )}
      {on && (
        <>
          <input
            type="search"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Find a channel"
            aria-label="Find a channel"
            className="w-full max-w-sm rounded-lg border border-ink-700 bg-ink-950 px-3 py-1.5 text-sm text-gray-100 outline-hidden focus:border-accent"
          />
          <ul
            aria-label="Channels they may watch"
            className="horde-scrollbar max-h-60 max-w-sm space-y-0.5 overflow-y-auto rounded-lg border border-ink-700 p-1"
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
                No channel here matches. Subscribe to a channel, or download
                from it, to be able to choose it.
              </li>
            )}
          </ul>
          <div className="flex items-center gap-3">
            <button
              type="button"
              className={PANEL_BTN}
              disabled={busy || (limited && !changed)}
              onClick={() =>
                void save(
                  picked,
                  `${user.username} can watch ${picked.length} ${
                    picked.length === 1 ? "channel" : "channels"
                  }`
                )
              }
            >
              Save allowed channels
            </button>
            <span
              className={`text-xs ${limited && changed ? "text-warning" : "text-muted"}`}
            >
              {picked.length} chosen
              {limited && changed ? ", not saved yet" : ""}
            </span>
          </div>
        </>
      )}
    </section>
  );
}
