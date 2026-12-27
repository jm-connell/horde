const LINE = {
  viewBox: "0 0 24 24",
  fill: "none",
  stroke: "currentColor",
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
} as const;

export function DownloadIcon({
  className = "h-4 w-4",
}: {
  className?: string;
}) {
  return (
    <svg {...LINE} strokeWidth="2" className={className}>
      <path d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19h14" />
    </svg>
  );
}

const R = 9;
const TURN = 2 * Math.PI * R;

/** Small circular progress ring. */
export function ProgressRing({
  progress,
  className = "h-4 w-4",
}: {
  progress: number;
  className?: string;
}) {
  return (
    <svg viewBox="0 0 24 24" className={`${className} -rotate-90`} aria-hidden>
      <circle
        cx="12"
        cy="12"
        r={R}
        fill="none"
        stroke="currentColor"
        strokeOpacity="0.25"
        strokeWidth="3"
      />
      <circle
        cx="12"
        cy="12"
        r={R}
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
        strokeLinecap="round"
        strokeDasharray={TURN}
        strokeDashoffset={TURN * (1 - Math.max(0, Math.min(1, progress)))}
      />
    </svg>
  );
}

/**
 * The Download button's icon: the arrow, which shrinks into a progress ring
 * while something downloads and becomes a check in a full ring when it is done.
 */
export function DownloadStateIcon({
  progress,
  done,
}: {
  /** 0 to 1, or null when nothing downloads. */
  progress: number | null;
  done: boolean;
}) {
  const active = progress !== null;
  const turn = 2 * Math.PI * 10.5;
  const shown = active ? Math.max(0.03, Math.min(1, progress)) : done ? 1 : 0;
  const move =
    "origin-center transition-[scale,opacity] duration-300 ease-fluid motion-reduce:transition-none";
  return (
    <svg {...LINE} strokeWidth="2" className="h-5.5 w-5.5 shrink-0">
      <circle
        cx="12"
        cy="12"
        r="10.5"
        className={`transition-opacity duration-200 ${active ? "opacity-25" : "opacity-0"}`}
      />
      <circle
        cx="12"
        cy="12"
        r="10.5"
        className="origin-center -rotate-90 transition-[stroke-dashoffset] duration-300 ease-linear motion-reduce:transition-none"
        strokeDasharray={turn}
        strokeDashoffset={turn * (1 - shown)}
        // A round cap draws a dot even at zero length.
        strokeOpacity={shown ? 1 : 0}
      />
      <path
        d="M12 4v11m0 0-4.5-4.5M12 15l4.5-4.5M5 19h14"
        className={`${move} ${active ? "scale-[0.56]" : done ? "scale-[0.2] opacity-0" : ""}`}
      />
      <path
        d="m5 12.5 4.5 4.5L19 7.5"
        strokeWidth="3"
        className={`${move} ${done && !active ? "scale-[0.6]" : "scale-[0.4] opacity-0"}`}
      />
    </svg>
  );
}

export function LibraryPlaceIcon() {
  return (
    <svg {...LINE} strokeWidth="1.8" className="h-5.5 w-5.5 shrink-0">
      <rect x="3" y="4" width="18" height="7" rx="2" />
      <rect x="3" y="13" width="18" height="7" rx="2" />
      <path d="M7 7.5h.01M7 16.5h.01" />
    </svg>
  );
}

export function DevicePlaceIcon({ computer }: { computer: boolean }) {
  return (
    <svg {...LINE} strokeWidth="1.8" className="h-5.5 w-5.5 shrink-0">
      {computer ? (
        <>
          <rect x="3" y="4" width="18" height="12" rx="2" />
          <path d="M8 20h8M12 16v4" />
        </>
      ) : (
        <>
          <rect x="6" y="2.5" width="12" height="19" rx="2.5" />
          <path d="M11 18.5h2" />
        </>
      )}
    </svg>
  );
}

/** A file with an arrow out of it: save the video as a plain file. */
export function SaveFileIcon({
  className = "h-4 w-4",
}: {
  className?: string;
}) {
  return (
    <svg {...LINE} strokeWidth="2" className={className}>
      <path d="M13 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V9zM13 3v6h6" />
      <path d="M12 12v5m0 0-2-2m2 2 2-2" />
    </svg>
  );
}
