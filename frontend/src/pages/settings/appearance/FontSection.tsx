import { api } from "../../../api";
import { describeError } from "../../../apiErrors";
import { useAuth } from "../../../context/AuthContext";
import { useConfirm } from "../../../context/ConfirmContext";
import { loadSettings } from "../../../hooks/useSettings";
import type { UiFont } from "../../../hooks/useSettings";
import { fontSelectOptions, labelFromFilename } from "../../../fonts";
import ThemedSelect from "../../../components/ThemedSelect";
import { FONT_SIZE_OPTIONS, INPUT, PANEL_BTN } from "../constants";
import { Chip, Section } from "../ui";
import { useSettingsPage } from "../context";
import type { AppearanceState } from "../useAppearanceState";

/** One of the three size settings; they share the same four steps. */
function SizeSetting({
  anchor,
  field,
  label,
  hint,
  terms,
}: {
  anchor: string;
  field: "fontSize" | "textSize" | "cardSize";
  label: string;
  hint: string;
  terms: string[];
}) {
  const { q, match, settings, update } = useSettingsPage();
  return (
    <div
      data-setting={anchor}
      className={
        q && !match(...terms, "small", "medium", "large", "xl")
          ? "hidden"
          : undefined
      }
    >
      <p className="text-sm font-medium text-gray-200">{label}</p>
      <p className="mb-2 text-xs text-muted">{hint}</p>
      <div role="group" aria-label={label} className="flex flex-wrap gap-2">
        {FONT_SIZE_OPTIONS.map((opt) => (
          <Chip
            key={opt.value}
            active={settings[field] === opt.value}
            onPointerDown={() => update({ [field]: opt.value })}
            className="py-1.5!"
          >
            {opt.label}
          </Chip>
        ))}
      </div>
    </div>
  );
}

export default function FontSection({
  appearance,
}: {
  appearance: AppearanceState;
}) {
  const { q, match, settings, update, showToast, showError } =
    useSettingsPage();
  const { customFontDraft, setCustomFontDraft, addCustomFontFromUrl } =
    appearance;
  const confirm = useConfirm();
  // Font files are stored on the server; only an administrator adds or deletes them.
  const { isAdmin } = useAuth();

  return (
    <Section
      anchor="font-section"
      title="Font and size"
      hidden={
        !!q &&
        !match(
          "font",
          "typeface",
          "typography",
          "google fonts",
          "jetbrains",
          "roboto",
          "ubuntu",
          "oxanium",
          "source sans",
          "electrolize",
          "space grotesk",
          "ibm plex",
          "inconsolata",
          "custom font",
          "small",
          "medium",
          "large",
          "xl",
          "font size",
          "text size",
          "interface size",
          "ui size",
          "card size",
          "zoom",
          "scale"
        )
      }
    >
      <div className="grid grid-cols-1 items-start gap-6 sm:grid-cols-2">
        <div
          data-setting="font"
          className={
            match(
              "font",
              "typeface",
              "typography",
              "google fonts",
              "jetbrains",
              "roboto",
              "ubuntu",
              "oxanium",
              "source sans",
              "electrolize",
              "space grotesk",
              "ibm plex",
              "inconsolata",
              "custom font"
            )
              ? undefined
              : q
                ? "hidden"
                : undefined
          }
        >
          <p className="mb-2 text-sm font-medium text-gray-200">Typeface</p>
          <ThemedSelect
            aria-label="Font"
            value={settings.uiFont}
            options={fontSelectOptions(settings.customFonts)}
            onChange={(value: UiFont) => update({ uiFont: value })}
            className="w-full min-w-48 max-w-[18rem]"
          />
        </div>
        {/* One block for the sizes: useSettings keeps it in place on screen
            while a new size reflows the page around it. */}
        <div data-font-size-control className="space-y-4">
          <SizeSetting
            anchor="font-size"
            field="fontSize"
            label="Interface size"
            hint="Everything: text, spacing and controls."
            terms={["interface size", "ui size", "zoom", "scale", "font size"]}
          />
          <SizeSetting
            anchor="text-size"
            field="textSize"
            label="Text size"
            hint="Text alone, on top of the interface size."
            terms={["text size", "font size"]}
          />
          <SizeSetting
            anchor="card-size"
            field="cardSize"
            label="Card size"
            hint="Video cards in the grids: bigger cards, fewer to a row."
            terms={["card size", "video cards", "thumbnail size", "columns"]}
          />
        </div>
      </div>

      {settings.uiFont === "custom" && (
        <div className="mt-4 w-full max-w-2xl space-y-3 rounded-lg border border-ink-700 bg-ink-950 p-4">
          <label className="block space-y-1.5">
            <span className="text-sm text-gray-300">
              Google Fonts URL or family name
            </span>
            <div className="flex flex-wrap gap-2">
              <input
                type="text"
                value={customFontDraft}
                onChange={(e) => setCustomFontDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addCustomFontFromUrl(customFontDraft);
                  }
                }}
                placeholder="e.g. Nunito or fonts.googleapis.com/css2?family=…"
                className={`${INPUT} flex-1`}
              />
              <button
                type="button"
                className={PANEL_BTN}
                onClick={() => addCustomFontFromUrl(customFontDraft)}
              >
                Add
              </button>
            </div>
          </label>
          {isAdmin && (
            <div className="space-y-1.5">
              <span className="block text-sm text-gray-300">
                Or upload a font file
              </span>
              <input
                type="file"
                accept=".woff2,.woff,.ttf,.otf,font/woff2,font/woff,font/ttf,font/otf"
                className="block w-full max-w-md text-sm text-gray-400 file:mr-3 file:rounded-lg file:border-0 file:bg-ink-800 file:px-3 file:py-1.5 file:text-sm file:text-gray-200"
                onChange={(e) => {
                  const file = e.target.files?.[0] ?? null;
                  e.target.value = "";
                  if (!file) return;
                  void (async () => {
                    try {
                      const result = await api.uploadFont(file);
                      const name = labelFromFilename(
                        result.filename || file.name
                      );
                      const current = loadSettings();
                      update({
                        customFonts: [
                          ...current.customFonts,
                          {
                            id: result.id,
                            name,
                            source: "file",
                          },
                        ],
                        uiFont: result.id,
                      });
                      showToast(`Saved “${name}”`);
                    } catch (err) {
                      showError(`Font upload failed: ${describeError(err)}`);
                    }
                  })();
                }}
              />
              <p className="text-xs text-muted">
                Saved fonts are added to the dropdown permanently and stored
                with your Horde data.
              </p>
            </div>
          )}
        </div>
      )}

      {settings.customFonts.some((f) => f.id === settings.uiFont) && (
        <button
          type="button"
          className={`${PANEL_BTN} mt-4`}
          onClick={async () => {
            const id = settings.uiFont;
            const entry = settings.customFonts.find((f) => f.id === id);
            // A member only drops it from their own list; the file stays.
            const deleteFile = entry?.source === "file" && isAdmin;
            const next = loadSettings().customFonts.filter((f) => f.id !== id);
            const ok = await confirm({
              title: "Remove this font?",
              body: `${entry?.name ?? "The font"} is removed from the dropdown${
                deleteFile ? " and its file is deleted from the server" : ""
              }.`,
              confirmLabel: "Remove",
              danger: true,
            });
            if (!ok) return;
            if (deleteFile) {
              try {
                await api.deleteFont(id);
              } catch (err) {
                showError(`Could not delete font: ${describeError(err)}`);
                return;
              }
            }
            update({
              customFonts: next,
              uiFont: "default",
            });
            showToast("Removed custom font");
          }}
        >
          Remove from dropdown
        </button>
      )}
    </Section>
  );
}
