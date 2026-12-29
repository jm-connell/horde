import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { describeError } from "../../apiErrors";
import { useAuth } from "../../context/AuthContext";
import { useToast } from "../../context/ToastContext";
import { appSettingsQuery, useUpdateAppSettings } from "../../queries/app";
import { queryKeys } from "../../queries/keys";
import { Toggle } from "./ui";

/**
 * Ask fetches no captions until there is AI to answer from them. Search uses
 * them without AI, so an administrator can have them fetched for that alone.
 */
export default function AskWithoutAi({ waiting }: { waiting: boolean }) {
  const { isAdmin } = useAuth();
  const { showError } = useToast();
  const without = useQuery(appSettingsQuery()).data?.ask_without_ai ?? false;
  const saveAppSettings = useUpdateAppSettings();
  const queryClient = useQueryClient();
  if (!waiting && !without) return null;

  const toggle = async () => {
    try {
      await saveAppSettings({ ask_without_ai: !without });
      void queryClient.invalidateQueries({ queryKey: queryKeys.ask.channels });
    } catch (err) {
      showError(`Could not save setting: ${describeError(err)}`);
    }
  };

  return (
    <div
      data-setting="ask-without-ai"
      className="space-y-3 rounded-lg border border-ink-700 bg-ink-950 p-3 text-sm text-gray-300"
    >
      {waiting && (
        <p>
          Horde starts reading captions once AI is set up
          {isAdmin && (
            <>
              {" "}
              in{" "}
              <Link to="/settings?tab=ai" className="text-accent underline">
                Settings → AI
              </Link>
            </>
          )}
          .
        </p>
      )}
      {isAdmin && (
        <label className="flex items-start justify-between gap-4">
          <span>
            <span className="block font-medium text-gray-200">
              Read captions without AI
            </span>
            <span className="block text-xs text-muted">
              Search then finds what was said in videos. Every channel here has
              its captions fetched from YouTube, about four videos a minute.
            </span>
          </span>
          <Toggle checked={without} onChange={() => void toggle()} />
        </label>
      )}
    </div>
  );
}
