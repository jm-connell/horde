import { PANEL_BTN, SUBHEAD } from "./constants";
import { Toggle } from "./ui";
import { withBase } from "../../basePath";

/**
 * The switch for the Jellyfin / Kodi / Plex files Horde can write beside the
 * media, and the button that deletes them again. Administrators only.
 */
export default function MediaServerFiles({
  enabled,
  onToggle,
  onRemove,
}: {
  enabled: boolean;
  onToggle: (on: boolean) => void;
  onRemove: () => void;
}) {
  return (
    <div className="border-t border-ink-700 pt-6">
      <div className="flex items-center justify-between gap-4">
        <div>
          <h3 id="settings-media-server-files" className={`${SUBHEAD} mb-0!`}>
            Media-server files
          </h3>
          <p className="mt-1 text-xs text-muted">
            Titles and artwork for Jellyfin, Kodi and Plex.{" "}
            <a
              href={withBase("/wiki/guides/media-servers/")}
              className="text-accent underline underline-offset-2"
            >
              Setup guide
            </a>
          </p>
        </div>
        <Toggle
          checked={enabled}
          onChange={() => onToggle(!enabled)}
          label="Write media-server files"
        />
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <button onClick={onRemove} disabled={enabled} className={PANEL_BTN}>
          Remove sidecar files
        </button>
        <span className="text-xs text-muted">
          {enabled ? "Turn this off first." : "Your videos stay."}
        </span>
      </div>
    </div>
  );
}
