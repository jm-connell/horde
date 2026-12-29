import { Link } from "react-router-dom";
import { useAuth } from "../../../context/AuthContext";
import { isAskChannelBusy, useAskChannels } from "../../../queries/ask";
import AddAskChannel from "../../ask/AddAskChannel";
import { askProgressText, findAskChannel } from "../../ask/askLinks";
import AskLimit from "./AskLimit";
import SettingsSection from "./SettingsSection";

/** Whether Ask indexes this channel's captions, how much of it, and turning it on. */
export default function AskSection({
  channel,
  channelUrl,
}: {
  channel: string;
  channelUrl: string | null;
}) {
  const { can } = useAuth();
  const manage = can("manage_ask");
  const channels = useAskChannels(true, { poll: true });
  const found = findAskChannel(channels.data?.items ?? [], channelUrl, channel);
  return (
    <SettingsSection
      id="ask"
      title="Ask"
      description="Index what this channel says in its videos, so the search bar finds it and Ask can answer from it."
      readOnlyNote={
        found || manage
          ? null
          : "Turning Ask on needs the Manage channel indexing permission."
      }
    >
      {found ? (
        <>
          <p className="text-sm text-gray-300">
            On · {askProgressText(found)}.
            {channels.data?.waiting_for_ai &&
              isAskChannelBusy(found) &&
              " Waiting until AI is set up."}
            {manage && (
              <>
                {" "}
                <Link
                  to="/settings?tab=library&find=ask-channels"
                  className="text-accent hover:underline"
                >
                  Manage in Settings
                </Link>
              </>
            )}
          </p>
          {manage && (
            <AskLimit key={`${found.id}-${found.limit}`} channel={found} />
          )}
        </>
      ) : manage && channelUrl ? (
        <AddAskChannel initialUrl={channelUrl} />
      ) : (
        <p className="text-sm text-muted">Off</p>
      )}
    </SettingsSection>
  );
}
