import type { AiPane } from "../types";
import type { AiPaneState } from "./useAiPaneState";
import ProvidersPane from "./ProvidersPane";
import FeaturesPane from "./FeaturesPane";
import JobsPane from "./JobsPane";
import TestsPane from "./TestsPane";
import { AiPageContext } from "./aiPageContext";
import { useAiCore } from "./useAiCore";
import { useAiPanes } from "./useAiPanes";

import { setItem } from "../../../storage";
const PANES: { id: AiPane; label: string }[] = [
  { id: "providers", label: "Providers" },
  { id: "features", label: "Features" },
  { id: "jobs", label: "Jobs" },
  { id: "tests", label: "Compare models" },
];

/** The pane is routing (`?pane=`), so the settings page owns it and passes it in. */
export default function AiTab({ paneState }: { paneState: AiPaneState }) {
  const { aiPane, setAiPane } = paneState;
  const core = useAiCore();
  const panes = useAiPanes(core, paneState);
  return (
    <AiPageContext.Provider value={{ ...core, ...panes }}>
      <div className="flex max-w-lg rounded-lg border border-ink-700 bg-ink-900 p-0.5">
        {PANES.map((pane) => {
          const active = aiPane === pane.id;
          return (
            <button
              key={pane.id}
              type="button"
              aria-pressed={active}
              onClick={() => {
                setAiPane(pane.id);
                setItem("horde.aiPane", pane.id);
              }}
              className={
                active
                  ? "flex-1 rounded-md bg-accent/15 px-3 py-1.5 text-sm font-medium text-accent sm:whitespace-nowrap"
                  : "flex-1 rounded-md px-3 py-1.5 text-sm font-medium text-gray-400 hover:text-gray-200 sm:whitespace-nowrap"
              }
            >
              {pane.label}
            </button>
          );
        })}
      </div>
      {aiPane === "providers" && <ProvidersPane />}
      {aiPane === "features" && <FeaturesPane />}
      {aiPane === "jobs" && <JobsPane />}
      {aiPane === "tests" && <TestsPane />}
    </AiPageContext.Provider>
  );
}
