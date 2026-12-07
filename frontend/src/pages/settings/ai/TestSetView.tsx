import { describeError } from "../../../apiErrors";
import { button } from "../../../components/buttons";
import { useTestSet } from "../../../queries/modelTests";
import type { TestSetVideo } from "../../../types";
import { formatUsdCost } from "../../../utils";
import { Section } from "../ui";

/** The test set as written: each sampled video's keys, and what the checks
 * dropped and why. */
export default function TestSetView({ onBack }: { onBack: () => void }) {
  const query = useTestSet(true);
  const back = (
    <button
      type="button"
      className={`${button("quiet", "sm")} -ml-2`}
      onClick={onBack}
    >
      ← Model tests
    </button>
  );
  if (query.isPending) {
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-muted">Loading the test set…</p>
      </div>
    );
  }
  if (query.isError) {
    return (
      <div className="space-y-3">
        {back}
        <p className="text-sm text-danger">
          Could not load the test set: {describeError(query.error)}
        </p>
      </div>
    );
  }
  const set = query.data;
  return (
    <div className="space-y-6">
      {back}
      <div className="space-y-1">
        <h2 className="text-base font-semibold text-gray-100">Test set</h2>
        <p className="text-xs text-muted">
          {set.videos} videos · written{" "}
          {new Date(set.written_at).toLocaleDateString()} by{" "}
          <span className="font-mono text-gray-300">{set.writer_model}</span> ·{" "}
          {formatUsdCost(set.cost_usd) || "$0"}. Each run is scored against
          these keys; Regenerate writes a new set from a new sample.
        </p>
      </div>
      <Section
        first
        title="Videos"
        description="What each feature should find in each sampled video."
      >
        <div className="space-y-3">
          {set.items.map((video) => (
            <VideoKeys key={video.id} video={video} />
          ))}
        </div>
      </Section>
      {set.dropped_videos.length > 0 && (
        <Section
          title="Dropped"
          description="Keys the checks left out, because the captions could not back them."
        >
          <ul
            data-testid="test-set-dropped"
            className="ui-panel divide-y divide-ink-800 rounded-lg border border-ink-700 bg-ink-900"
          >
            {set.dropped_videos.map((entry, i) => (
              <li key={`${entry.video}-${i}`} className="px-4 py-2 text-sm">
                <span className="break-words text-gray-100">
                  {entry.title || entry.video}
                </span>
                <span className="block text-xs break-words text-muted">
                  {entry.reason}
                </span>
              </li>
            ))}
          </ul>
        </Section>
      )}
    </div>
  );
}

function VideoKeys({ video }: { video: TestSetVideo }) {
  return (
    <div
      data-testid="test-set-video"
      className="ui-panel space-y-2 rounded-lg border border-ink-700 bg-ink-900 px-4 py-3"
    >
      <div>
        <p className="text-sm font-medium break-words text-gray-100">
          {video.title}
        </p>
        <p className="text-xs text-muted">{video.channel}</p>
      </div>
      <Keys
        label="Its summary says"
        items={video.facts.map((group) => group.join(" or "))}
      />
      <Keys
        label="Its tags cover"
        items={video.topics.map((group) => group.join(" or "))}
      />
      <Keys
        label="New parts begin at"
        items={video.parts.map((p) => `“${p.at}…” (${p.about.join(" or ")})`)}
      />
      <Keys
        label="Searches that find it"
        items={video.searches.map(
          (s) =>
            `${s.q} (${s.kind === "caption" ? "words from its captions" : "describes it"})`
        )}
      />
      <Keys
        label="Questions it answers"
        items={video.questions.map((q) => `${q.q} — ${q.reference}`)}
      />
    </div>
  );
}

function Keys({ label, items }: { label: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="text-xs">
      <p className="font-medium text-gray-300">{label}</p>
      <ul className="list-inside list-disc space-y-0.5 text-gray-200">
        {items.map((item, i) => (
          <li key={i} className="break-words">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}
