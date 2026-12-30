import { Toggle } from "../pages/settings/ui";
import { DEFAULT_PRESET_OPTIONS } from "../presets";
import ThemedSelect from "./ThemedSelect";

/**
 * "Download new uploads" of a channel that is being added, with the quality
 * they are saved in beside it while it is on (Subscriptions and Download).
 */
export default function NewUploadsOption({
  on,
  onToggle,
  preset,
  onPreset,
}: {
  on: boolean;
  onToggle: () => void;
  preset: string;
  onPreset: (preset: string) => void;
}) {
  return (
    <div className="flex items-center gap-2.5">
      <label className="flex items-center gap-2.5">
        <Toggle checked={on} onChange={onToggle} />
        Download new uploads
      </label>
      {on && (
        <ThemedSelect
          aria-label="Quality of new uploads"
          size="compact"
          value={preset}
          options={DEFAULT_PRESET_OPTIONS}
          onChange={onPreset}
        />
      )}
    </div>
  );
}
