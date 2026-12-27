import { useId } from "react";

export type PlaylistMode = "subscribe" | "import" | "videos";

type Option = [mode: PlaylistMode, label: string, hint: string];

const PLAYLIST_OPTIONS: Option[] = [
  [
    "import",
    "Download as playlist",
    "One-time download, with the videos kept together as a playlist in Horde.",
  ],
  [
    "subscribe",
    "Subscribe",
    "Sync with the YouTube playlist and download new videos as they appear.",
  ],
  [
    "videos",
    "Download videos",
    "Download them like regular videos, without organizing into a playlist.",
  ],
];

const CHANNEL_OPTIONS: Option[] = [
  [
    "videos",
    "Download videos",
    "Pick some or all of the channel’s videos and download them once.",
  ],
  [
    "subscribe",
    "Subscribe",
    "Follow the channel and download its new uploads as they come out.",
  ],
  [
    "import",
    "Download as playlist",
    "Like Download videos, and also keeps them together as a playlist in Horde.",
  ],
];

/** What a pasted playlist or channel link can become. */
export default function PlaylistModePicker({
  playlistMode,
  onChange,
  isChannel,
  canSubscribe,
}: {
  playlistMode: PlaylistMode;
  onChange: (mode: PlaylistMode) => void;
  isChannel: boolean;
  canSubscribe: boolean;
}) {
  const headingId = useId();
  const options = (isChannel ? CHANNEL_OPTIONS : PLAYLIST_OPTIONS).filter(
    ([mode]) => mode !== "subscribe" || canSubscribe
  );
  return (
    <div role="group" aria-labelledby={headingId}>
      <p id={headingId} className="mb-2 text-sm font-medium text-gray-300">
        {isChannel ? "Channel action" : "Playlist action"}
      </p>
      <div
        className={`grid grid-cols-1 gap-2 ${
          options.length === 3 ? "sm:grid-cols-3" : "sm:grid-cols-2"
        }`}
      >
        {options.map(([mode, label, hint]) => (
          <button
            key={mode}
            type="button"
            aria-pressed={playlistMode === mode}
            onClick={() => onChange(mode)}
            className={`rounded-lg border px-3 py-2.5 text-left transition-colors ${
              playlistMode === mode
                ? "border-accent bg-accent/15 text-accent"
                : "border-ink-700 bg-ink-950 text-gray-300 hover:border-ink-600"
            }`}
          >
            <span className="block text-sm font-medium">{label}</span>
            <span
              className={`mt-1 block text-xs font-normal leading-relaxed ${
                playlistMode === mode ? "text-accent/80" : "text-muted"
              }`}
            >
              {hint}
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}
