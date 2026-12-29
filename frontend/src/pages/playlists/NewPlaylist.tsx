import { useId, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "../../api";
import { describeError } from "../../apiErrors";
import {
  channelNameInLink,
  pastedLink,
  playlistBoxKind,
} from "../../clipboard";
import Collapse from "../../components/Collapse";
import PlaylistVisibilityPicker from "../../components/PlaylistVisibilityPicker";
import ThemedSelect from "../../components/ThemedSelect";
import { button } from "../../components/buttons";
import { useAuth } from "../../context/AuthContext";
import { useConfirm } from "../../context/ConfirmContext";
import { useToast } from "../../context/ToastContext";
import { useSettings } from "../../hooks/useSettings";
import { LARGE_IMPORT, largeImportConfirm } from "../../largeImport";
import { PRESET_ORDER, presetOptionLabel } from "../../presets";
import { usePresets } from "../../queries/app";
import type { Playlist, PlaylistVisibility } from "../../types";
import DownloadPopup from "./DownloadPopup";

/**
 * One box for a new playlist: a name creates one here, the link of a YouTube
 * playlist subscribes to it. What belongs on the Download page is sent there.
 */
export default function NewPlaylist({
  onCreated,
}: {
  onCreated: (playlist: Playlist) => void;
}) {
  const { can } = useAuth();
  const { showError } = useToast();
  const confirm = useConfirm();
  const inputId = useId();
  const [text, setText] = useState("");
  const [popupDismissed, setPopupDismissed] = useState(false);
  const [settings] = useSettings();
  // Null until the user picks one: their default quality.
  const [pickedPreset, setPickedPreset] = useState<string | null>(null);
  const preset = pickedPreset ?? settings.defaultDownloadPreset;
  const allPresets = usePresets([...PRESET_ORDER]);
  // Anyone may make a private playlist; App-wide takes the Manage playlists grant.
  const canShare = can("manage_playlists");
  const [chosenVisibility, setVisibility] = useState<PlaylistVisibility>(
    canShare ? "public" : "private"
  );
  const visibility: PlaylistVisibility = canShare
    ? chosenVisibility
    : "private";

  const canDownload = can("download");
  const kind = playlistBoxKind(text);
  const link = pastedLink(text) ?? "";
  const subscribes = kind === "playlist";
  const elsewhere = kind === "channel" || kind === "video";

  const create = useMutation({
    mutationFn: async () => {
      if (!subscribes) return api.createPlaylist(text.trim(), { visibility });
      const count = (await api.previewPlaylist(link)).entries.length;
      if (count > LARGE_IMPORT && !(await confirm(largeImportConfirm(count)))) {
        return null;
      }
      return api.importPlaylist(link, preset, { subscribe: true, visibility });
    },
    onSuccess: (created) => {
      if (!created) return; // Decided against a large one: keep the link.
      setText("");
      onCreated(created);
    },
    onError: (err) =>
      showError(
        `Could not ${subscribes ? "subscribe to" : "create"} playlist: ${describeError(err)}`
      ),
  });
  // Two clicks in a row both come before the pending state is drawn.
  const submitting = useRef(false);
  const ready =
    text.trim() !== "" && !elsewhere && (!subscribes || canDownload);

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!ready || submitting.current) return;
        submitting.current = true;
        create.mutate(undefined, {
          onSettled: () => {
            submitting.current = false;
          },
        });
      }}
      className="ui-panel relative z-10 mb-6 flex flex-wrap items-start gap-x-8 gap-y-4 rounded-xl bg-ink-900 p-5 ring-1 ring-ink-700"
    >
      <div className="min-w-0 flex-1 basis-80">
        <label htmlFor={inputId} className="mb-1.5 block text-sm text-gray-400">
          {canDownload ? "Create or Import playlist" : "Create playlist"}
        </label>
        <div className="relative flex gap-2">
          <input
            id={inputId}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              setPopupDismissed(false);
            }}
            placeholder={
              canDownload
                ? "New playlist name or YouTube link"
                : "New playlist name"
            }
            autoComplete="off"
            className="min-w-0 flex-1 rounded-lg border border-ink-700 bg-ink-950 px-3 py-2 text-sm text-gray-100 outline-hidden focus:border-accent"
          />
          <button
            type="submit"
            disabled={create.isPending || !ready}
            className={`${button("primary")} shrink-0`}
          >
            {!subscribes
              ? "Create"
              : create.isPending
                ? "Subscribing…"
                : "Subscribe"}
          </button>
          {elsewhere && canDownload && !popupDismissed && (
            <DownloadPopup
              name={
                kind === "video"
                  ? "this video"
                  : (channelNameInLink(link) ?? "this channel")
              }
              url={link}
              onDismiss={() => setPopupDismissed(true)}
            />
          )}
        </div>
        {kind !== "name" && !canDownload && (
          <p className="mt-2 text-xs text-muted">
            Your account cannot download videos, so only a name works here.
          </p>
        )}
        <Collapse open={subscribes && canDownload}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pt-3">
            <span className="shrink-0 text-sm text-gray-400">
              Max resolution
            </span>
            <ThemedSelect
              aria-label="Max resolution"
              value={preset}
              options={allPresets.map((p) => ({
                value: p,
                label: presetOptionLabel(p, undefined),
              }))}
              onChange={setPickedPreset}
              className="w-44 shrink-0"
              buttonClassName="w-full py-2"
            />
            <p className="min-w-40 flex-1 text-xs leading-snug text-muted">
              Downloads its videos now, and new ones as they are added.
            </p>
          </div>
        </Collapse>
      </div>
      <PlaylistVisibilityPicker
        value={visibility}
        onChange={setVisibility}
        canShare={canShare}
      />
    </form>
  );
}
