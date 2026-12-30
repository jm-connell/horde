import HelpTip from "../../../components/HelpTip";
import { useSettingsPage } from "../context";
import { useAiPage } from "./aiPageContext";
import { Section, SettingRow, Toggle } from "../ui";
import {
  CHAPTER_MODE_OPTIONS,
  INPUT_COMPACT,
  SUBHEAD,
  SUMMARY_LENGTH_OPTIONS,
  SUMMARY_LENGTH_TIP,
} from "../constants";

export default function FeaturesPane() {
  const { q, match } = useSettingsPage();
  const { aiDraft, setAiDraft, saveAi } = useAiPage();

  return (
    <Section
      anchor="ai-features"
      first
      // The pane is called Features; a search shows its rows without the groups.
      title={q ? "Features" : undefined}
      hidden={
        !match(
          "lyrics",
          "3 minutes",
          "summary",
          "use subtitles for search and categories",
          "embeddings",
          "embeddings",
          "ai video summaries",
          "summarize",
          "ai video chapters",
          "timestamps",
          "transcript",
          "generate chapters",
          "automatic",
          "button",
          "on download",
          "ai video chat",
          "ask",
          "conversation",
          "summary length",
          "short",
          "medium",
          "long",
          "category match strictness",
          "categories",
          "score",
          "add tags with ai",
          "enrich tags llm",
          "re-check tags after",
          "rescan",
          "tag days",
          "check for duplicates with ai",
          "captions",
          "watch"
        )
      }
    >
      <div className="space-y-3">
        <Group title="Watch page" />
        <SettingRow
          title="AI video summaries"
          description="Needs captions."
          hidden={
            !!q &&
            !match(
              "AI video summaries",
              "summary",
              "summarize",
              "captions",
              "watch"
            )
          }
          control={
            <Toggle
              checked={aiDraft.ai_summaries}
              onChange={() => saveAi({ ai_summaries: !aiDraft.ai_summaries })}
            />
          }
        />
        {aiDraft.ai_summaries && (
          <SettingRow
            title="Summary length"
            hidden={
              !!q &&
              !match(
                "Summary length",
                "summarize",
                "short",
                "medium",
                "long",
                "3 minutes",
                "lyrics"
              )
            }
            control={
              <div className="flex items-center gap-2">
                <HelpTip text={SUMMARY_LENGTH_TIP} />
                <div className="ui-panel flex rounded-lg border border-ink-700 bg-ink-900 p-0.5">
                  {SUMMARY_LENGTH_OPTIONS.map((opt) => {
                    const selected = aiDraft.summary_length === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        aria-pressed={selected}
                        onClick={() =>
                          void saveAi({ summary_length: opt.value })
                        }
                        className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                          selected
                            ? "bg-accent/15 text-accent"
                            : "text-gray-400 hover:text-gray-200"
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            }
          />
        )}
        <SettingRow
          title="AI video chapters"
          description="Only for videos without timestamps in the description."
          hidden={
            !!q &&
            !match(
              "AI video chapters",
              "timestamps",
              "captions",
              "watch",
              "transcript"
            )
          }
          control={
            <Toggle
              checked={aiDraft.ai_chapters}
              onChange={() => saveAi({ ai_chapters: !aiDraft.ai_chapters })}
            />
          }
        />
        {aiDraft.ai_chapters && (
          <SettingRow
            title="Generate chapters"
            hidden={
              !!q &&
              !match(
                "Generate chapters",
                "download",
                "watch",
                "automatic",
                "button",
                "on download"
              )
            }
            control={
              <div className="ui-panel flex rounded-lg border border-ink-700 bg-ink-900 p-0.5">
                {CHAPTER_MODE_OPTIONS.map((opt) => {
                  const selected = aiDraft.ai_chapters_mode === opt.value;
                  return (
                    <button
                      key={opt.value}
                      type="button"
                      aria-pressed={selected}
                      onClick={() =>
                        void saveAi({ ai_chapters_mode: opt.value })
                      }
                      className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                        selected
                          ? "bg-accent/15 text-accent"
                          : "text-gray-400 hover:text-gray-200"
                      }`}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            }
          />
        )}
        <SettingRow
          title="AI video chat"
          hidden={
            !!q &&
            !match("AI video chat", "ask", "conversation", "watch", "captions")
          }
          control={
            <Toggle
              checked={aiDraft.ai_chat}
              onChange={() => saveAi({ ai_chat: !aiDraft.ai_chat })}
            />
          }
        />
        <Group title="Search and categories" />
        <SettingRow
          title="Use subtitles for search and categories"
          hidden={
            !!q &&
            !match("Use subtitles for search and categories", "embeddings")
          }
          control={
            <Toggle
              checked={aiDraft.use_subtitles}
              onChange={() => saveAi({ use_subtitles: !aiDraft.use_subtitles })}
            />
          }
        />
        <SettingRow
          title="Category match strictness"
          description="Higher means fewer, closer matches."
          hidden={
            !!q && !match("Category match strictness", "categories", "score")
          }
          control={
            <input
              type="number"
              min={0.2}
              max={0.9}
              step={0.05}
              aria-label="Category match strictness"
              value={aiDraft.category_min_score}
              onChange={(e) => {
                const n = parseFloat(e.target.value);
                if (Number.isNaN(n)) return;
                setAiDraft((d) => ({
                  ...d,
                  category_min_score: n,
                }));
              }}
              onBlur={(e) => {
                const n = parseFloat(e.target.value);
                const clamped = Math.min(
                  0.9,
                  Math.max(0.2, Number.isNaN(n) ? 0.55 : n)
                );
                const rounded = Math.round(clamped * 100) / 100;
                void saveAi({ category_min_score: rounded });
              }}
              className={INPUT_COMPACT}
            />
          }
        />
        <Group title="Tags" />
        <SettingRow
          title="Add tags with AI"
          description="Skips videos whose tags you edited."
          hidden={!!q && !match("Add tags with AI", "enrich tags llm")}
          control={
            <Toggle
              checked={aiDraft.enrich_tags}
              onChange={() => saveAi({ enrich_tags: !aiDraft.enrich_tags })}
            />
          }
        />
        {aiDraft.enrich_tags && (
          <SettingRow
            title="Re-check tags after"
            hidden={!!q && !match("Re-check tags after", "rescan", "tag days")}
            control={
              <div className="flex items-center gap-2">
                <input
                  type="number"
                  min={7}
                  max={365}
                  step={1}
                  value={aiDraft.tag_rescan_days}
                  onChange={(e) => {
                    const n = Number(e.target.value);
                    if (!Number.isFinite(n)) return;
                    setAiDraft((d) => ({
                      ...d,
                      tag_rescan_days: Math.max(
                        7,
                        Math.min(365, Math.round(n))
                      ),
                    }));
                  }}
                  onBlur={() => {
                    const days = Math.max(
                      7,
                      Math.min(365, Math.round(aiDraft.tag_rescan_days || 90))
                    );
                    void saveAi({ tag_rescan_days: days });
                  }}
                  className={INPUT_COMPACT}
                />
                <span className="text-xs text-muted">days</span>
              </div>
            }
          />
        )}
        <Group title="Import" />
        <SettingRow
          title="Check for duplicates with AI"
          hidden={!!q && !match("Check for duplicates with AI")}
          control={
            <Toggle
              checked={aiDraft.ai_duplicates}
              onChange={() => saveAi({ ai_duplicates: !aiDraft.ai_duplicates })}
            />
          }
        />
      </div>
    </Section>
  );
}

/** The heading of the rows under it; a search shows single rows, so none then. */
function Group({ title }: { title: string }) {
  const { q } = useSettingsPage();
  if (q) return null;
  return (
    <h3
      className={`${SUBHEAD} mt-5 border-t border-ink-700 pt-5 first:mt-0 first:border-t-0 first:pt-0`}
    >
      {title}
    </h3>
  );
}
