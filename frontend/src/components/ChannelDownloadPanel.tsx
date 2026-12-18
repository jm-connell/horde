import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import {
  usePlaybackLayout,
  usePlaybackSession,
} from "../context/PlaybackContext";
import {
  formatApproxSize,
  mergePinnedPreset,
  PRESET_ORDER,
  presetOptionLabel,
} from "../presets";
import { useAnimatedLayout } from "../hooks/useAnimatedLayout";
import { avoidMiniPlayerStyle } from "../utils/miniPlayerLayout";
import type { ChannelStat } from "../types";
import type { PendingChannelDownload } from "../hooks/useChannelDownloadQueue";
import { youtubeThumbnailUrl } from "../utils";
import ChannelDownloadEditModal from "./ChannelDownloadEditModal";
import RollingNumber from "./RollingNumber";
import { secondsText } from "./rollingNumber";
import ThemedSelect from "./ThemedSelect";
import { button } from "./buttons";

/**
 * The toast a channel feed shows while a download waits out its few seconds:
 * what is about to download and at which resolution, with time to change it,
 * start it now or cancel. Nothing shows while nothing is waiting.
 *
 * It sits in the bottom-left corner: Ask, the mini player and the app's own
 * toasts all open bottom-right, and it must not cover what the user is typing.
 */
export default function ChannelDownloadPanel({
  onDefaultPresetChange,
  allPresets,
  pending,
  channels,
  editingId,
  onSetEditingId,
  onUpdatePending,
  onCancel,
  onSubmitNow,
  queueDockedBottom = false,
}: {
  /** Remembers a resolution picked here for the downloads that follow. */
  onDefaultPresetChange: (preset: string) => void;
  allPresets: string[];
  pending: PendingChannelDownload[];
  channels: ChannelStat[];
  editingId: number | null;
  onSetEditingId: (id: number | null) => void;
  onUpdatePending: (
    tempId: number,
    patch: Partial<PendingChannelDownload>
  ) => void;
  onCancel: (tempId: number) => void;
  onSubmitNow: (tempId: number) => void;
  /** When true, lift panel above the bottom-docked playback queue. */
  queueDockedBottom?: boolean;
}) {
  const { queue, miniPlayerActive } = usePlaybackSession();
  const { miniPlayerRect, miniPlayerCornerAnchor } = usePlaybackLayout();
  const queueVisible = queue.length > 0;
  const liftAboveQueue = queueVisible && queueDockedBottom;
  const [viewport, setViewport] = useState(() => ({
    width: typeof window !== "undefined" ? window.innerWidth : 0,
    height: typeof window !== "undefined" ? window.innerHeight : 0,
  }));

  useEffect(() => {
    const onResize = () =>
      setViewport({ width: window.innerWidth, height: window.innerHeight });
    window.addEventListener("resize", onResize, { passive: true });
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const positionStyle = avoidMiniPlayerStyle(
    miniPlayerActive ? miniPlayerRect : null,
    {
      viewportWidth: viewport.width,
      viewportHeight: viewport.height,
      panelWidthRem: 20,
      cornerAnchor: miniPlayerActive && miniPlayerCornerAnchor,
      queueBottomLiftPx: liftAboveQueue
        ? Math.min(viewport.height * 0.34, 272)
        : undefined,
    }
  );

  // Glide when the panel changes anchor (mini player opened, closed or moved
  // to the other side), not on every pixel of a mini player drag.
  const panelRef = useRef<HTMLDivElement>(null);
  useAnimatedLayout(
    panelRef,
    ["left", "right", "top", "bottom"].filter((k) => k in positionStyle).join()
  );

  const editingItem = pending.find((p) => p.tempId === editingId) ?? null;
  const presetOptions = allPresets.length > 0 ? allPresets : [...PRESET_ORDER];

  const panelShell =
    "ui-panel ui-panel-legible pointer-events-auto rounded-xl border border-ink-700 bg-ink-900 p-3 shadow-2xl ring-1 ring-ink-700";

  if (pending.length === 0) return null;

  // One card, however many wait: the rest are counted on it.
  const visiblePending = pending.slice(0, 1);
  const hiddenCount = pending.length - visiblePending.length;

  return createPortal(
    <>
      <div ref={panelRef} style={positionStyle} className="flex flex-col gap-2">
        {visiblePending.map((item) => {
          const preview = item.preview;
          const qualityOptions =
            preview &&
            !preview.is_playlist &&
            preview.available_presets.length > 0
              ? mergePinnedPreset(preview.available_presets, item.preset)
              : presetOptions;
          const sizeLabel = item.previewLoading
            ? "…"
            : formatApproxSize(preview?.preset_sizes?.[item.preset]);
          const thumbSrc = youtubeThumbnailUrl(
            item.entry.id,
            item.entry.thumbnail_url
          );

          return (
            <div
              key={item.tempId}
              data-horde="download-toast"
              className={`${panelShell} transition-[opacity,translate] duration-200 ease-fluid starting:-translate-x-2 starting:opacity-0 motion-reduce:starting:translate-x-0`}
            >
              <div className="flex gap-3">
                <div className="h-14 w-24 shrink-0 overflow-hidden rounded-lg bg-ink-800">
                  {thumbSrc ? (
                    <img
                      loading="lazy"
                      decoding="async"
                      width={96}
                      height={56}
                      src={thumbSrc}
                      alt=""
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full items-center justify-center text-[10px] text-muted">
                      No preview
                    </div>
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-sm font-medium text-gray-100">
                    {item.title || item.entry.title || "Untitled"}
                  </p>
                  <p className="truncate text-xs text-muted">{item.channel}</p>
                  <div className="mt-1.5 flex flex-wrap items-center gap-2">
                    <ThemedSelect
                      aria-label="Download resolution"
                      size="compact"
                      value={item.preset}
                      options={qualityOptions.map((p) => ({
                        value: p,
                        label: presetOptionLabel(p, preview?.preset_sizes),
                      }))}
                      onChange={(preset) => {
                        onUpdatePending(item.tempId, { preset });
                        onDefaultPresetChange(preset);
                      }}
                      className="max-w-full min-w-0 flex-1"
                      buttonClassName="w-full"
                    />
                    {sizeLabel && (
                      <span className="text-xs text-muted">{sizeLabel}</span>
                    )}
                  </div>
                </div>
              </div>
              <div className="mt-2 flex items-center justify-between gap-2">
                <span className="text-xs text-muted">
                  {item.submitting ? (
                    "Starting…"
                  ) : (
                    <>
                      {hiddenCount > 0
                        ? `+${hiddenCount} more · `
                        : "Downloading in "}
                      <RollingNumber
                        value={item.secondsLeft}
                        format={secondsText}
                      />
                    </>
                  )}
                </span>
                <div className="flex gap-1">
                  <button
                    type="button"
                    onClick={() => onSetEditingId(item.tempId)}
                    className={button("secondary", "xs")}
                  >
                    Edit
                  </button>
                  <button
                    type="button"
                    onClick={() => onSubmitNow(item.tempId)}
                    disabled={item.submitting}
                    className="rounded-md bg-accent/15 px-2 py-1 text-xs font-medium text-accent hover:bg-accent/25 disabled:opacity-50"
                  >
                    Now
                  </button>
                  <button
                    type="button"
                    onClick={() => onCancel(item.tempId)}
                    disabled={item.submitting}
                    className="rounded-md px-2 py-1 text-xs text-muted hover:text-danger disabled:opacity-50"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {editingItem && (
        <ChannelDownloadEditModal
          item={editingItem}
          allPresets={allPresets}
          channels={channels}
          onClose={() => onSetEditingId(null)}
          onSave={(patch) => onUpdatePending(editingItem.tempId, patch)}
          onDownloadNow={() => {
            onSubmitNow(editingItem.tempId);
            onSetEditingId(null);
          }}
        />
      )}
    </>,
    document.body
  );
}
