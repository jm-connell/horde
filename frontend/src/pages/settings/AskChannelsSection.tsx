import { useState } from "react";
import { button } from "../../components/buttons";
import LoadingIndicator from "../../components/LoadingIndicator";
import { useAskChannels } from "../../queries/ask";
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
          Ask cannot index or search: this server's SQLite has no FTS5. The
          official Horde images include it.
        </p>
      )}
      {!reading && (
        <p className="rounded-lg border border-warning/30 bg-warning/10 p-3 text-sm text-warning">
          Reading captions is off, so nothing new is indexed.
        </p>
      )}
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
        <p className="py-4 text-sm text-muted">No channels yet</p>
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
