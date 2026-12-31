import { useEffect, useId, useRef, useState } from "react";
import { api, thumbnailUrl } from "../api";
import type { ChannelStat, ImportSuggestion, Video } from "../types";
import { formatDuration, formatResolution, formatSize } from "../utils";
import ChannelPicker from "./ChannelPicker";
import { ChevronIcon } from "./icons";
import { button } from "./buttons";
import { withBase } from "../basePath";
import { useAskToDiscard } from "../hooks/useAskToDiscard";
import { useHoldUpNext } from "../hooks/useHoldUpNext";
import { useBackToClose } from "../hooks/useBackToClose";

interface DraftState {
  title: string;
  channel: string;
  channel_url: string;
  tags: string;
  description: string;
  notes: string;
  source_url: string;
  published_at: string;
  thumbnail_url: string;
}

function toDraft(v: Video): DraftState {
  return {
    title: v.title ?? "",
    channel: v.channel ?? "",
    channel_url: v.channel_url ?? "",
    tags: v.tags.join(", "),
    description: v.description ?? "",
    notes: v.notes ?? "",
    source_url: v.source_url ?? "",
    published_at: v.published_at ? v.published_at.slice(0, 10) : "",
    thumbnail_url: "",
  };
}

/** The non-empty fields of a suggestion, as draft values. */
function suggestionDraft(s: ImportSuggestion): Partial<DraftState> {
  const out: Partial<DraftState> = {};
  if (s.title) out.title = s.title;
  if (s.channel) out.channel = s.channel;
  if (s.channel_url) out.channel_url = s.channel_url;
  if (s.description) out.description = s.description;
  if (s.source_url) out.source_url = s.source_url;
  if (s.published_at) out.published_at = s.published_at.slice(0, 10);
  if (s.tags?.length) out.tags = s.tags.join(", ");
  // Only an explicit lookup fills the thumbnail: saving fails when it cannot be
  // fetched, and a server without internet should still approve offline files.
  if (s.thumbnail_url && s.sources?.includes("youtube")) {
    out.thumbnail_url = s.thumbnail_url;
  }
  return out;
}

interface ThumbCandidate {
  index: number;
  at_seconds: number;
  url: string;
}

interface Props {
  video: Video;
  onSaved: (updated: Video) => void;
  onCancel?: () => void;
  saveLabel?: string;
  // Require title + channel before saving (used by the import flow).
  requireChannel?: boolean;
  focusField?: "notes";
  /** Values to fill into the form (import suggestions, a YouTube lookup). */
  prefill?: ImportSuggestion | null;
}

export default function VideoEditForm({
  video,
  onSaved,
  onCancel,
  saveLabel = "Save",
  requireChannel = false,
  focusField,
  prefill,
}: Props) {
  const fieldId = useId();
  const notesRef = useRef<HTMLTextAreaElement>(null);
  const [draft, setDraft] = useState<DraftState>(toDraft(video));
  // The draft as it was opened. (The video is read again while it is open.)
  const [initial, setInitial] = useState(draft);
  const askToCancel = useAskToDiscard(
    JSON.stringify(draft) !== JSON.stringify(initial),
    () => onCancel?.()
  );
  useBackToClose(onCancel !== undefined, askToCancel);
  useHoldUpNext();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thumbVersion, setThumbVersion] = useState(0);
  const [channels, setChannels] = useState<ChannelStat[]>([]);
  const [candidates, setCandidates] = useState<ThumbCandidate[]>([]);
  const [candIndex, setCandIndex] = useState(0);
  const [candLoading, setCandLoading] = useState(false);
  const [candVersion, setCandVersion] = useState(0);
  /** Pictures that did not load: still being made, or made anew elsewhere. */
  const [broken, setBroken] = useState<string[]>([]);

  useEffect(() => {
    if (focusField === "notes") {
      notesRef.current?.focus();
    }
  }, [focusField]);

  useEffect(() => {
    let active = true;
    api
      .listChannels({ sort: "alphabetical", order: "asc" })
      .then((rows) => {
        if (active) setChannels(rows);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, []);

  // Auto-generate frame picks for import queue items.
  useEffect(() => {
    if (!requireChannel) return;
    let cancelled = false;
    (async () => {
      setCandLoading(true);
      try {
        const res = await api.generateThumbnailCandidates(video.id, 8);
        if (cancelled) return;
        setCandidates(res.candidates);
        setCandIndex(0);
        setCandVersion((v) => v + 1);
        if (res.candidates.length > 0) {
          await api.selectThumbnailCandidate(video.id, res.candidates[0].index);
          if (!cancelled) setThumbVersion((v) => v + 1);
        }
      } catch {
        // Keep the scanner-generated thumb if candidate gen fails.
      } finally {
        if (!cancelled) setCandLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [video.id, requireChannel]);

  // Keep draft in sync when the parent swaps to another video.
  useEffect(() => {
    setDraft(toDraft(video));
    setInitial(toDraft(video));
    setCandidates([]);
    setCandIndex(0);
    setError(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset the draft only when switching videos; a refreshed `video` object must not clobber in-progress edits
  }, [video.id]);

  // After the reset above: fill in what Horde suggests, over the draft. Once
  // per distinct suggestion: the list reloads after every approval, and a
  // reloaded (equal) suggestion must not undo what the user typed since.
  const appliedPrefill = useRef<string | null>(null);
  useEffect(() => {
    if (!prefill) return;
    const key = `${video.id}:${JSON.stringify(prefill)}`;
    if (appliedPrefill.current === key) return;
    appliedPrefill.current = key;
    setDraft((d) => ({ ...d, ...suggestionDraft(prefill) }));
  }, [prefill, video.id]);

  const set = (key: keyof DraftState, value: string) =>
    setDraft((d) => ({ ...d, [key]: value }));

  const canSave = requireChannel
    ? Boolean(draft.title.trim() && draft.channel.trim())
    : Boolean(draft.title.trim());

  const save = async () => {
    if (!canSave) {
      setError(
        requireChannel
          ? "Title and channel are required to approve."
          : "Title is required."
      );
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const initial = toDraft(video);
      const payload: Parameters<typeof api.updateVideo>[1] = {};

      const title = draft.title.trim();
      if (title !== initial.title.trim()) payload.title = title;

      const channel = draft.channel.trim();
      if (channel !== initial.channel.trim()) {
        payload.channel = channel || undefined;
      }

      const channelUrl = draft.channel_url.trim() || null;
      const initialChannelUrl = initial.channel_url.trim() || null;
      if (channelUrl !== initialChannelUrl) payload.channel_url = channelUrl;

      const tags = draft.tags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      const initialTags = initial.tags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
      if (tags.join("\0") !== initialTags.join("\0")) payload.tags = tags;

      const description = draft.description.trim() || undefined;
      const initialDescription = initial.description.trim() || undefined;
      if (description !== initialDescription) {
        payload.description = description;
      }

      const notes = draft.notes.trim() || null;
      const initialNotes = initial.notes.trim() || null;
      if (notes !== initialNotes) payload.notes = notes;

      const sourceUrl = draft.source_url.trim() || undefined;
      const initialSourceUrl = initial.source_url.trim() || undefined;
      if (sourceUrl !== initialSourceUrl) payload.source_url = sourceUrl;

      const publishedAt = draft.published_at
        ? new Date(draft.published_at).toISOString()
        : null;
      const initialPublishedAt = initial.published_at
        ? new Date(initial.published_at).toISOString()
        : null;
      if (publishedAt !== initialPublishedAt) {
        payload.published_at = publishedAt;
      }

      const thumbUrl = draft.thumbnail_url.trim();
      if (thumbUrl) payload.thumbnail_url = thumbUrl;

      // Import approve still requires sending title/channel even if unchanged.
      if (requireChannel) {
        payload.title = title;
        payload.channel = channel || undefined;
      } else if (!Object.keys(payload).length) {
        onSaved(video);
        return;
      }

      const updated = await api.updateVideo(video.id, payload);
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  };

  const onUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      await api.uploadThumbnail(video.id, file);
      setThumbVersion((v) => v + 1);
      setCandidates([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    }
  };

  const loadCandidates = async () => {
    setCandLoading(true);
    setError(null);
    try {
      const res = await api.generateThumbnailCandidates(video.id, 8);
      setCandidates(res.candidates);
      setCandIndex(0);
      setCandVersion((v) => v + 1);
      if (res.candidates.length > 0) {
        await api.selectThumbnailCandidate(video.id, res.candidates[0].index);
        setThumbVersion((v) => v + 1);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not generate thumbnails"
      );
    } finally {
      setCandLoading(false);
    }
  };

  const showCandidate = async (next: number) => {
    if (candidates.length === 0) return;
    const idx = (next + candidates.length) % candidates.length;
    setCandIndex(idx);
    try {
      await api.selectThumbnailCandidate(video.id, candidates[idx].index);
      setThumbVersion((v) => v + 1);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not set thumbnail");
    }
  };

  const thumb = thumbnailUrl(video);
  const resLabel = formatResolution(video.height_px);
  const sizeLabel = formatSize(video.file_size);
  const durLabel = formatDuration(video.duration_sec);
  const stats = [resLabel, sizeLabel, durLabel].filter(Boolean).join(" · ");

  const inputClass =
    "w-full rounded-lg border border-ink-700 bg-ink-950 px-3 py-2 text-sm text-gray-100 placeholder-muted outline-hidden focus:border-accent";
  const labelClass = "mb-1 block text-xs font-medium text-gray-300";

  const activeCand = candidates[candIndex];
  const previewSrc = [
    activeCand && withBase(`${activeCand.url}?v=${candVersion}`),
    thumb && `${thumb}?v=${thumbVersion}`,
  ].find((src) => src && !broken.includes(src));

  return (
    <div className="ui-panel rounded-xl bg-ink-900 p-5 ring-1 ring-ink-700">
      <div className="grid grid-cols-1 gap-5 md:grid-cols-[240px_1fr]">
        <div>
          <div className="relative aspect-video w-full overflow-hidden rounded-lg bg-ink-800">
            {previewSrc ? (
              <img
                loading="lazy"
                decoding="async"
                width={320}
                height={180}
                src={previewSrc}
                alt={video.title}
                onError={() => setBroken((b) => [...b, previewSrc])}
                className="h-full w-full object-cover"
              />
            ) : (
              <div className="flex h-full items-center justify-center text-muted">
                {candLoading ? "Making a thumbnail…" : "No thumbnail"}
              </div>
            )}
            {candidates.length > 1 && (
              <>
                <button
                  type="button"
                  onClick={() => void showCandidate(candIndex - 1)}
                  className="absolute left-1 top-1/2 -translate-y-1/2 rounded-md bg-ink-950/80 px-2 py-1 text-sm text-gray-100 hover:bg-ink-950"
                  title="Previous frame"
                  aria-label="Previous frame"
                >
                  <ChevronIcon className="rotate-90" />
                </button>
                <button
                  type="button"
                  onClick={() => void showCandidate(candIndex + 1)}
                  className="absolute right-1 top-1/2 -translate-y-1/2 rounded-md bg-ink-950/80 px-2 py-1 text-sm text-gray-100 hover:bg-ink-950"
                  title="Next frame"
                  aria-label="Next frame"
                >
                  <ChevronIcon className="-rotate-90" />
                </button>
                <span className="absolute bottom-1 left-1/2 -translate-x-1/2 rounded-sm bg-ink-950/80 px-2 py-0.5 text-[10px] text-gray-300">
                  {candIndex + 1} / {candidates.length}
                </span>
              </>
            )}
          </div>
          <div className="mt-3 space-y-1 text-xs text-muted">
            <p className="truncate" title={video.file_path}>
              {video.file_path}
            </p>
            {stats && <p>{stats}</p>}
            {(video.width_px || video.height_px) && (
              <p>
                {video.width_px ?? "?"}×{video.height_px ?? "?"}
                {video.frame_rate ? ` · ${video.frame_rate} fps` : ""}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={() => void loadCandidates()}
            disabled={candLoading}
            className={`${button("secondary", "sm")} mt-3 w-full`}
          >
            {candLoading
              ? "Generating…"
              : candidates.length
                ? "Regenerate frames"
                : "Auto-generate thumbnails"}
          </button>
          <label className="mt-3 block">
            <span className={labelClass}>Upload thumbnail</span>
            <input
              type="file"
              accept="image/*"
              onChange={onUpload}
              className="block w-full text-xs text-gray-400 file:mr-3 file:rounded-md file:border-0 file:bg-ink-700 file:px-3 file:py-1.5 file:text-xs file:text-accent hover:file:bg-ink-600"
            />
          </label>
          <div className="mt-2">
            <span className={labelClass}>Or thumbnail URL</span>
            <input
              aria-label="Thumbnail URL"
              value={draft.thumbnail_url}
              onChange={(e) => set("thumbnail_url", e.target.value)}
              placeholder="https://…"
              className={inputClass}
            />
          </div>
        </div>

        <div className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor={`${fieldId}-title`} className={labelClass}>
                Title{requireChannel ? " *" : ""}
              </label>
              <input
                id={`${fieldId}-title`}
                value={draft.title}
                onChange={(e) => set("title", e.target.value)}
                className={inputClass}
              />
            </div>
            <div>
              <label className={labelClass}>
                Channel{requireChannel ? " *" : ""}
              </label>
              <ChannelPicker
                value={draft.channel}
                onChange={(v) => set("channel", v)}
                channels={channels}
                placeholder={
                  requireChannel ? "Type or pick a channel…" : "Channel name"
                }
                autocomplete
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor={`${fieldId}-tags`} className={labelClass}>
                Tags (comma separated)
              </label>
              <input
                id={`${fieldId}-tags`}
                value={draft.tags}
                onChange={(e) => set("tags", e.target.value)}
                placeholder="music, live, 2024"
                className={inputClass}
              />
            </div>
            <div>
              <label htmlFor={`${fieldId}-published_at`} className={labelClass}>
                Publish date
              </label>
              <input
                id={`${fieldId}-published_at`}
                type="date"
                value={draft.published_at}
                onChange={(e) => set("published_at", e.target.value)}
                className={inputClass}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor={`${fieldId}-source_url`} className={labelClass}>
                Source URL
              </label>
              <input
                id={`${fieldId}-source_url`}
                value={draft.source_url}
                onChange={(e) => set("source_url", e.target.value)}
                placeholder="https://…"
                className={inputClass}
              />
            </div>
            <div>
              <label htmlFor={`${fieldId}-channel_url`} className={labelClass}>
                Channel URL
              </label>
              <input
                id={`${fieldId}-channel_url`}
                value={draft.channel_url}
                onChange={(e) => set("channel_url", e.target.value)}
                placeholder="https://…"
                className={inputClass}
              />
            </div>
          </div>

          <div>
            <label htmlFor={`${fieldId}-description`} className={labelClass}>
              Description
            </label>
            <textarea
              id={`${fieldId}-description`}
              value={draft.description}
              onChange={(e) => set("description", e.target.value)}
              rows={3}
              className={`${inputClass} resize-y`}
            />
          </div>

          <div>
            <div className="mb-1 flex items-baseline justify-between gap-2">
              <label
                htmlFor={`${fieldId}-notes`}
                className={labelClass + " mb-0"}
              >
                Notes
              </label>
            </div>
            <textarea
              id={`${fieldId}-notes`}
              ref={notesRef}
              value={draft.notes}
              onChange={(e) => set("notes", e.target.value)}
              rows={2}
              placeholder="Personal note about this video…"
              className={`${inputClass} resize-y`}
            />
          </div>

          {error && <p className="text-sm text-danger">{error}</p>}

          <div className="flex justify-end gap-2">
            {onCancel && (
              <button onClick={onCancel} className={button("secondary")}>
                Cancel
              </button>
            )}
            <button
              onClick={save}
              disabled={saving || !canSave}
              className={button("primary")}
            >
              {saving ? "Saving…" : saveLabel}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
