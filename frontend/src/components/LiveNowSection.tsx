import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useSettings } from "../hooks/useSettings";
import { useStreamWarmup } from "../hooks/useStreamWarmup";
import ChannelAvatar from "./ChannelAvatar";
import { useLiveNow } from "../queries/follows";
import { formatViewerCount } from "../utils/followUrl";
import { joinDotList } from "../utils";
import RollingNumber from "./RollingNumber";

const VISIBLE_ROWS = 5;

/**
 * Subscribed channels that are live, in the library sidebar. Renders nothing
 * unless the setting is on and at least one stream is live.
 */
export default function LiveNowSection() {
  const [settings] = useSettings();
  const navigate = useNavigate();
  const [expanded, setExpanded] = useState(false);
  const { live } = useLiveNow({ enabled: settings.showLiveStreams });
  const warmup = useStreamWarmup();
  if (!settings.showLiveStreams || live.length === 0) return null;
  const rows = expanded ? live : live.slice(0, VISIBLE_ROWS);
  return (
    <section aria-label="Live now" className="mb-2" data-horde="live-now">
      <h3 className="flex items-center gap-1.5 px-2 pb-1 text-[10px] font-semibold uppercase tracking-wide text-muted">
        <span
          aria-hidden="true"
          className="inline-block h-1.5 w-1.5 rounded-full bg-red-500/80"
        />
        Live
        <RollingNumber
          value={live.length}
          className="font-normal normal-case"
        />
      </h3>
      <ul className="space-y-0.5">
        {rows.map((item) => {
          const sub = joinDotList([item.title, item.game]);
          const href = `/watch?url=${encodeURIComponent(item.watch_url)}&channel=${encodeURIComponent(item.channel_name ?? "")}`;
          return (
            <li key={item.video_id}>
              <button
                type="button"
                title={[item.title, item.game].filter(Boolean).join(" · ")}
                onClick={() => navigate(href)}
                {...warmup(href)}
                className="flex w-full min-w-0 items-center gap-2.5 rounded-lg px-2 py-1 text-left hover:bg-ink-800"
              >
                <ChannelAvatar
                  channel={item.channel_name ?? "?"}
                  channelUrl={item.channel_url}
                  size="h-6 w-6 text-[11px]"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm text-gray-300">
                    {item.channel_name ?? item.channel_url}
                  </span>
                  {(sub || item.viewers != null) && (
                    <span className="block truncate text-xs text-muted">
                      {sub}
                      {item.viewers != null && (
                        <>
                          {sub && " · "}
                          <RollingNumber
                            value={item.viewers}
                            format={formatViewerCount}
                          />{" "}
                          watching
                        </>
                      )}
                    </span>
                  )}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {live.length > VISIBLE_ROWS && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="w-full rounded-lg px-2 py-1 text-left text-xs text-muted hover:bg-ink-800 hover:text-gray-300"
        >
          {expanded ? "Show less" : `Show all (${live.length})`}
        </button>
      )}
    </section>
  );
}
