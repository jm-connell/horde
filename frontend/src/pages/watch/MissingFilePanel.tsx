import { button } from "../../components/buttons";
import type { Video } from "../../types";
import { effectiveSourceUrl } from "../../utils";

/**
 * In the player's place for a video restored without its file (status
 * `missing`): says so, and offers to download it again where it can be.
 */
export default function MissingFilePanel({
  video,
  canDownload,
  downloading,
  onDownloadAgain,
}: {
  video: Video;
  canDownload: boolean;
  downloading: boolean;
  onDownloadAgain: () => void;
}) {
  const source = effectiveSourceUrl(video);
  return (
    <div
      data-horde="missing-file"
      className="flex aspect-video w-full flex-col items-center justify-center gap-3 px-6 text-center"
    >
      <p className="text-base font-medium text-gray-100">
        This video's file isn't on this server.
      </p>
      {!source ? (
        <p className="max-w-md text-sm text-gray-300">
          It can't be downloaded again: it was imported, and the file wasn't in
          the backup.
        </p>
      ) : canDownload ? (
        <button
          type="button"
          className={button("primary")}
          disabled={downloading}
          onClick={onDownloadAgain}
        >
          {downloading ? "Starting…" : "Download again"}
        </button>
      ) : (
        <p className="max-w-md text-sm text-gray-300">
          Someone who may download videos can get it again.
        </p>
      )}
    </div>
  );
}
