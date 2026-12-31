import { useQuery, useQueryClient } from "@tanstack/react-query";
import { describeError } from "../../apiErrors";
import { useToast } from "../../context/ToastContext";
import { appSettingsQuery, useUpdateAppSettings } from "../../queries/app";
import { queryKeys } from "../../queries/keys";
import { SettingRow, Toggle } from "./ui";

/** Whether Horde fetches captions from YouTube at all, for every channel. */
export default function AskReadingSetting() {
  const { showError } = useToast();
  const queryClient = useQueryClient();
  const reading = useQuery(appSettingsQuery()).data?.ask_read_captions;
  const saveAppSettings = useUpdateAppSettings();

  const change = async () => {
    try {
      await saveAppSettings({ ask_read_captions: !reading });
      void queryClient.invalidateQueries({ queryKey: queryKeys.ask.channels });
    } catch (err) {
      showError(`Could not save setting: ${describeError(err)}`);
    }
  };

  return (
    <SettingRow
      anchor="ask-read-captions"
      title="Read captions in the background"
      description="For all channels. Off keeps what is indexed."
      control={
        <Toggle
          checked={reading ?? true}
          disabled={reading == null}
          onChange={() => void change()}
        />
      }
    />
  );
}
