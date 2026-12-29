import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { describeError } from "../../apiErrors";
import { button } from "../../components/buttons";
import LoadingIndicator from "../../components/LoadingIndicator";
import { useAuth } from "../../context/AuthContext";
import { useToast } from "../../context/ToastContext";
import { useUpdateAppSettings } from "../../queries/app";
import { useAskChannels } from "../../queries/ask";
import { queryKeys } from "../../queries/keys";
import AddAskChannel from "../ask/AddAskChannel";
import AskChannelRow from "../ask/AskChannelRow";

/** The channels whose captions Ask indexes: progress, and adding or changing them. */
export default function AskChannelsSection() {
  const channels = useAskChannels(true, { poll: true });
  const [adding, setAdding] = useState(false);
  const items = channels.data?.items ?? [];
  const reading = channels.data?.reading ?? true;

  return (
    <div className="space-y-3">
      {channels.data && !channels.data.available && (
        <p
          role="alert"
          className="rounded-lg bg-danger/10 p-3 text-sm text-danger"
        >
          This server's SQLite has no full-text search (FTS5), so Ask cannot
          index or search. The official Horde images include it.
        </p>
      )}
      {!reading && <ReadingOff />}
      {adding ? (
        <div className="ui-panel rounded-xl bg-ink-900 p-4 ring-1 ring-ink-700">
          <AddAskChannel onAdded={() => setAdding(false)} />
          <button
            type="button"
            className={`${button("quiet", "sm")} mt-2`}
            onClick={() => setAdding(false)}
          >
            Cancel
          </button>
        </div>
      ) : (
        <button
          type="button"
          className={button("secondary", "sm")}
          onClick={() => setAdding(true)}
        >
          Add channel
        </button>
      )}
      {channels.isLoading ? (
        <LoadingIndicator />
      ) : items.length === 0 ? (
        <p className="py-4 text-sm text-muted">
          No channels yet. Add one to start indexing its captions.
        </p>
      ) : (
        <ul className="space-y-3">
          {items.map((c) => (
            <AskChannelRow key={c.id} channel={c} reading={reading} />
          ))}
        </ul>
      )}
    </div>
  );
}

/**
 * Ask can turn fetching captions off for an administrator. There is no switch
 * for it while it is on; once off, this says so and turns it on again.
 */
function ReadingOff() {
  const { isAdmin } = useAuth();
  const { showError } = useToast();
  const queryClient = useQueryClient();
  const saveAppSettings = useUpdateAppSettings();
  const turnOn = async () => {
    try {
      await saveAppSettings({ ask_read_captions: true });
      void queryClient.invalidateQueries({ queryKey: queryKeys.ask.channels });
    } catch (err) {
      showError(`Could not save setting: ${describeError(err)}`);
    }
  };
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
      <p className="min-w-0 flex-1 basis-60">
        Reading captions is turned off, so nothing new is indexed. What is
        indexed already still works.
      </p>
      {isAdmin && (
        <button
          type="button"
          className={button("secondary", "sm")}
          onClick={() => void turnOn()}
        >
          Turn on
        </button>
      )}
    </div>
  );
}
