import { Link } from "react-router-dom";
import { button } from "../../components/buttons";
import { ArrowIcon, CloseIcon } from "../../components/icons";

/** Under the playlist box when a channel or a video was pasted: its place is Downloads. */
export default function DownloadPopup({
  name,
  url,
  onDismiss,
}: {
  name: string;
  url: string;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      className="absolute left-0 top-full z-20 mt-2 flex w-full max-w-md items-center gap-3 rounded-xl bg-ink-900 py-2.5 pl-4 pr-2 shadow-xl ring-1 ring-ink-600 transition-[opacity,translate] duration-200 ease-fluid starting:-translate-y-1 starting:opacity-0 motion-reduce:starting:translate-y-0"
    >
      <p className="min-w-0 flex-1 text-sm wrap-anywhere text-gray-200">
        Download {name}?
      </p>
      <Link
        to={`/download?url=${encodeURIComponent(url)}`}
        className={`${button("primary", "xs")} inline-flex shrink-0 items-center gap-1.5`}
      >
        Downloads <ArrowIcon className="rotate-180" />
      </Link>
      <button
        type="button"
        onClick={onDismiss}
        aria-label="Dismiss"
        className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md text-gray-400 hover:bg-ink-800 hover:text-gray-200"
      >
        <CloseIcon />
      </button>
    </div>
  );
}
