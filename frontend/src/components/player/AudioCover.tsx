import FadeImage from "../FadeImage";
import { NoteIcon } from "../icons";

/**
 * Over the empty picture of a file with sound only: its thumbnail, when there
 * is one, and a badge that says it is audio. Presses go through to the player.
 */
export default function AudioCover({
  poster,
  isMini,
}: {
  poster: string | null;
  isMini: boolean;
}) {
  return (
    <div
      data-horde="audio-cover"
      className="pointer-events-none absolute inset-0 bg-black"
    >
      {poster && (
        <FadeImage
          src={poster}
          alt=""
          fallback={null}
          className="h-full w-full object-contain"
        />
      )}
      {/* The mini player has its title and buttons along the top. */}
      <span
        className={`absolute flex items-center gap-1 rounded-sm bg-black/80 px-1.5 py-0.5 text-[11px] font-medium leading-normal text-white ${
          isMini ? "bottom-2 left-2" : "left-3 top-3"
        }`}
      >
        <NoteIcon />
        Audio only
      </span>
    </div>
  );
}
