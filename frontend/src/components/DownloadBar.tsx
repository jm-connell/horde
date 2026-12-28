/**
 * A download's progress bar (DESIGN.md "Progress"). `working` sweeps a light
 * along the fill, or along the empty track while there is no percentage yet,
 * so a bar that stands still does not look stuck.
 */
export default function DownloadBar({
  percent,
  working,
  className = "",
}: {
  /** 0 to 100. */
  percent: number;
  working: boolean;
  className?: string;
}) {
  return (
    <div
      className={`relative h-1.5 w-full overflow-hidden rounded-full bg-ink-700 ${className}`}
    >
      <div
        className="h-full w-full rounded-full bg-accent transition-transform duration-300 ease-linear"
        style={{ transform: `translateX(${percent - 100}%)` }}
      />
      {working && (
        <span
          aria-hidden
          data-horde="download-sheen"
          className="pointer-events-none absolute inset-y-0 left-0 overflow-hidden rounded-full"
          style={{ width: `${percent || 100}%` }}
        >
          <span
            className={`absolute inset-0 animate-[horde-search-sheen_1.8s_ease-in-out_infinite] bg-gradient-to-r from-transparent from-25% to-transparent to-75% motion-reduce:hidden ${
              percent ? "via-white/45" : "via-accent/50"
            }`}
          />
        </span>
      )}
    </div>
  );
}
