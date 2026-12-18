import { PANEL_BTN } from "../constants";
import { useAiPage } from "./aiPageContext";

/** Offers to re-embed the library after the embedding model changed. */
export default function ReindexPrompt() {
  const { reindexPrompt, setReindexPrompt, runAiProcess } = useAiPage();
  if (!reindexPrompt) return null;
  return (
    <div className="ui-panel rounded-lg border border-warning/30 bg-warning/10 px-3 py-2 text-xs text-warning">
      <p>{reindexPrompt}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        <button
          type="button"
          className={PANEL_BTN}
          onClick={() => {
            setReindexPrompt(null);
            void runAiProcess("reindex_embeds");
          }}
        >
          Re-embed
        </button>
        <button
          type="button"
          className={PANEL_BTN}
          onClick={() => setReindexPrompt(null)}
        >
          Not now
        </button>
      </div>
    </div>
  );
}
