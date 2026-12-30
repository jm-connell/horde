import { Toggle } from "../pages/settings/ui";
import { PRESET_ORDER, qualityLabel } from "../presets";
import ThemedSelect from "./ThemedSelect";

/** Short names: on a phone the row has little room. */
const OPTIONS = PRESET_ORDER.map((value) => ({
  value: value as string,
  label: qualityLabel(value),
}));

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
          options={OPTIONS}
          onChange={onPreset}
          className="shrink-0"
        />
      )}
    </div>
  );
}
