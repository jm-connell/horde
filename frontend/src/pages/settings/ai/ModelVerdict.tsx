import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { queryKeys } from "../../../queries/keys";
import type { ModelTestSetting } from "../../../types";
import { formatUsdCost } from "../../../utils";
import { useSettingsPage } from "../context";
import { useAiPage } from "./aiPageContext";
import { pct, recommend, type ModelScore } from "./modelTestReport";
import { KIND_LABEL } from "./modelTestsText";

/** The model setting each run tests, as Settings saves it. */
const SAVE_FIELD: Record<
  ModelTestSetting,
  "embed_model" | "chat_model" | "help_model"
> = {
  embedding: "embed_model",
  background: "chat_model",
  assistant: "help_model",
};

/** "In use" (the setting's model now) and "Recommended" (Horde's pick). */
export function ModelBadges({
  inUse,
  recommended = false,
}: {
  inUse: boolean;
  recommended?: boolean;
}) {
  return (
    <>
      {inUse && (
        <span className="rounded-full bg-success/15 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-success">
          In use
        </span>
      )}
      {recommended && (
        <span
          title="Horde's pick for this setting"
          className="rounded-full bg-accent/15 px-2 py-0.5 text-xs font-medium whitespace-nowrap text-accent"
        >
          Recommended
        </span>
      )}
    </>
  );
}

/** Saves ``model`` as the setting's model; "In use" once it is. */
export function UseModel({
  setting,
  model,
  inUse,
}: {
  setting: ModelTestSetting;
  model: string;
  inUse: boolean;
}) {
  const { saveModels } = useAiPage();
  const { showError } = useSettingsPage();
  const client = useQueryClient();
  const [saving, setSaving] = useState(false);
  if (inUse) {
    return <span className="text-xs text-success">In use</span>;
  }
  return (
    <button
      type="button"
      className={button("secondary", "xs")}
      disabled={saving}
      aria-label={`Use ${model}`}
      onClick={async () => {
        setSaving(true);
        try {
          await saveModels({ [SAVE_FIELD[setting]]: model });
          await client.invalidateQueries({
            queryKey: queryKeys.modelTests.overview,
          });
        } catch (err) {
          showError(describeError(err));
        } finally {
          setSaving(false);
        }
      }}
    >
      Use
    </button>
  );
}

/** The model to use of those a run tested, why, and each one's score and
 *  cost, best first. */
export function Verdict({
  setting,
  scores,
  current,
  named = false,
  actions = false,
  children,
}: {
  setting: ModelTestSetting;
  scores: ModelScore[];
  /** The setting's model now. */
  current: string | undefined;
  /** Heads the card with the setting's name. */
  named?: boolean;
  /** Offers Use beside each model. */
  actions?: boolean;
  children?: ReactNode;
}) {
  const pick = recommend(scores, current);
  const ranked = [...scores].sort((a, b) => (b.score ?? -1) - (a.score ?? -1));
  return (
    <div
      data-testid={`verdict-${setting}`}
      className="ui-panel space-y-2 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-gray-100">
          {named ? `${KIND_LABEL[setting]}: ` : ""}
          {pick ? (
            <>
              {named ? "use " : "Use "}
              <span className="font-mono break-all">{pick.model}</span>
            </>
          ) : (
            "no model scored"
          )}
        </h3>
        {pick && <ModelBadges inUse={pick.model === current} />}
      </div>
      {pick && <p className="text-xs text-muted">{pick.reason}</p>}
      <ul className="space-y-1">
        {ranked.map((s) => (
          <li
            key={s.model}
            className="flex flex-wrap items-center justify-between gap-x-3"
          >
            <span className="min-w-0 font-mono text-xs break-words text-gray-200">
              {s.model}
            </span>
            {/* Wraps as one under a long name. */}
            <span className="ml-auto flex items-center gap-3">
              <span
                className={`w-12 text-right text-sm font-semibold ${
                  s.model === pick?.model ? "text-accent" : "text-gray-100"
                }`}
              >
                {pct(s.score)}
              </span>
              <span className="w-16 text-right text-xs text-muted">
                {s.cost != null ? formatUsdCost(s.cost) || "$0" : "–"}
              </span>
              <span className="w-14 text-right">
                {actions ? (
                  <UseModel
                    setting={setting}
                    model={s.model}
                    inUse={s.model === current}
                  />
                ) : (
                  <ModelBadges inUse={s.model === current} />
                )}
              </span>
            </span>
          </li>
        ))}
      </ul>
      {children}
    </div>
  );
}
