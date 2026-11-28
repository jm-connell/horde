import { button } from "../../components/buttons";

/**
 * In place of the library when its first load failed: a failure must not read
 * as an empty library.
 */
export default function LibraryLoadError({
  retrying,
  onRetry,
}: {
  retrying: boolean;
  onRetry: () => void;
}) {
  return (
    <div role="alert" className="py-20 text-center text-muted">
      <p className="text-lg">Your library could not be loaded.</p>
      <p className="mt-1 text-sm">
        The server did not send the list of videos. Try again in a moment.
      </p>
      <button
        type="button"
        className={`${button("secondary", "sm")} mt-4`}
        disabled={retrying}
        onClick={onRetry}
      >
        {retrying ? "Retrying…" : "Retry"}
      </button>
    </div>
  );
}
