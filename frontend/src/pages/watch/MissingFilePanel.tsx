import { button } from "../../components/buttons";
import type { Video } from "../../types";
import { effectiveSourceUrl } from "../../utils";

/**
 * In the player's place for a video whose file is not on disk: restored
 * without it, or moved, renamed or deleted outside Horde since. Says so, where
 * the file belongs, and offers to download it again where it can be.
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
  const place = <span className="wrap-break-word">{video.file_path}</span>;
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
          It can't be downloaded again: there is no link to download it from. If
          you still have the file, put it back in the media folder as {place}.
        </p>
      ) : canDownload ? (
        <>
          <button
            type="button"
            className={button("primary")}
            disabled={downloading}
            onClick={onDownloadAgain}
          >
            {downloading ? "Starting…" : "Download again"}
          </button>
          <p className="max-w-md text-xs text-muted">
            Moved or renamed it? Put it back in the media folder as {place}.
          </p>
        </>
      ) : (
        <p className="max-w-md text-sm text-gray-300">
          Someone who may download videos can get it again.
        </p>
      )}
    </div>
  );
}
