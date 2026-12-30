import { useId, useState, type FormEvent } from "react";
import HelpTip from "../../../components/HelpTip";
import { useAuth } from "../../../context/AuthContext";
import {
  FEED_INDEX_TIP,
  formatCatalogProgress,
  showChannelIndexButton,
  type CatalogProgress,
} from "../../libraryCatalogProgress";
import { button } from "../../../components/buttons";
import SettingsSection, { fieldLabel } from "./SettingsSection";

const box = "rounded-lg border border-ink-700 bg-ink-950/50 p-4";

/** Rare actions: rename the channel and (re)build its video list. */
export default function ManageSection({
  channel,
  youtube,
  catalogProgress,
  indexing,
  onIndex,
  name,
  onName,
  onRename,
}: {
  channel: string;
  youtube: boolean;
  catalogProgress: CatalogProgress | null;
  indexing: boolean;
  onIndex: () => void;
  /** What the name field holds. */
  name: string;
  onName: (name: string) => void;
  onRename: (newName: string) => Promise<void>;
}) {
  const { can } = useAuth();
  const canRename = can("edit_metadata");
  const canIndex = can("download");
  const [renaming, setRenaming] = useState(false);
  const nameId = useId();
  const trimmed = name.trim();

  const submitRename = async (event: FormEvent) => {
    event.preventDefault();
    if (!trimmed || trimmed === channel) return;
    setRenaming(true);
    try {
      await onRename(trimmed);
    } finally {
      setRenaming(false);
    }
  };

  if (!canRename && !youtube) return null;
  return (
    <SettingsSection
      id="manage"
      title="Manage"
      description="Less common changes to the channel itself."
    >
      <div className="space-y-3">
        {canRename && (
          <form className={box} onSubmit={(e) => void submitRename(e)}>
            <label htmlFor={nameId} className={fieldLabel}>
              Channel name
            </label>
            <div className="flex flex-wrap gap-2">
              <input
                id={nameId}
                value={name}
                onChange={(e) => onName(e.target.value)}
                className="min-w-0 flex-1 rounded-lg border border-ink-700 bg-ink-950 px-3 py-1.5 text-sm text-gray-100 outline-hidden focus:border-accent"
              />
              <button
                type="submit"
                disabled={renaming || !trimmed || trimmed === channel}
                className={button("secondary", "sm")}
              >
                {renaming ? "Renaming…" : "Rename"}
              </button>
            </div>
            <p className="mt-1.5 text-xs text-muted">
              Changes the channel name on every video in it.
            </p>
          </form>
        )}

        {youtube && catalogProgress && (
          <div className={box}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="flex items-center gap-1.5 text-sm font-medium text-gray-200">
                  Video list
                  <HelpTip text={FEED_INDEX_TIP} placement="bottom" />
                </p>
                <p
                  className={`text-xs ${
                    catalogProgress.status === "error"
                      ? "text-danger"
                      : "text-muted"
                  }`}
                >
                  {formatCatalogProgress(catalogProgress)}
                </p>
              </div>
              {canIndex &&
                (indexing || showChannelIndexButton(catalogProgress)) && (
                  <button
                    type="button"
                    onClick={onIndex}
                    disabled={indexing}
                    className={button("secondary", "sm")}
                  >
                    {indexing ? "Queuing…" : "List videos"}
                  </button>
                )}
            </div>
            {catalogProgress.lastError && (
              <p className="mt-1.5 text-xs text-danger">
                {catalogProgress.lastError}
              </p>
            )}
          </div>
        )}
      </div>
    </SettingsSection>
  );
}
