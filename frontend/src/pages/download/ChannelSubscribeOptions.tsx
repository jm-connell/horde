import { Link } from "react-router-dom";
import { Toggle } from "../settings/ui";

/** What subscribing to a pasted channel turns on, in place of its video list. */
export default function ChannelSubscribeOptions({
  already,
  downloadNew,
  onDownloadNew,
  mayIndex,
  indexAsk,
  onIndexAsk,
}: {
  already: boolean;
  downloadNew: boolean;
  onDownloadNew: (on: boolean) => void;
  mayIndex: boolean;
  indexAsk: boolean;
  onIndexAsk: (on: boolean) => void;
}) {
  const subscriptions = (
    <Link to="/subscriptions" className="text-accent hover:underline">
      Subscriptions
    </Link>
  );
  if (already) {
    return (
      <p className="text-sm text-gray-300">
        You already subscribe to this channel. Change what it downloads in{" "}
        {subscriptions}.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm text-gray-200">
        <label className="flex items-center gap-2.5">
          <Toggle
            checked={downloadNew}
            onChange={() => onDownloadNew(!downloadNew)}
          />
          Download new uploads
        </label>
        {mayIndex && (
          <label className="flex items-center gap-2.5">
            <Toggle checked={indexAsk} onChange={() => onIndexAsk(!indexAsk)} />
            Index for Ask and search
          </label>
        )}
      </div>
      <p className="text-xs text-muted">
        Videos it already has are not downloaded. Change this later in{" "}
        {subscriptions}.
      </p>
    </div>
  );
}
