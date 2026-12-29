import { useEffect, useState } from "react";
import ThemedSelect from "../../components/ThemedSelect";
import type { ChatPosition, StreamQuality } from "../../hooks/useSettings";
import {
  CHAT_POSITION_OPTIONS,
  INPUT_COMPACT,
  SPEED_STEPS,
  STREAM_QUALITY_OPTIONS,
  SUBTITLE_SIZES,
} from "./constants";
import { Chip, Section, SettingRow, Toggle } from "./ui";
import { useSettingsPage } from "./context";
import { connectivity } from "../../offline/connectivity";
import { useConnectivity } from "../../offline/hooks";
import HotkeysSection from "./HotkeysSection";
import SponsorBlockSection from "./SponsorBlockSection";

export default function PlaybackTab() {
  const { q, match, settings, update } = useSettingsPage();
  const net = useConnectivity();
  const offlineMode = net.status === "offline";
  const [holdDraft, setHoldDraft] = useState(String(settings.holdPlaybackRate));

  useEffect(() => {
    setHoldDraft(String(settings.holdPlaybackRate));
  }, [settings.holdPlaybackRate]);

  const commitHoldRate = (raw: string) => {
    const n = Number(raw);
    if (raw.trim() === "" || !Number.isFinite(n)) {
      setHoldDraft(String(settings.holdPlaybackRate));
      return;
    }
    update({ holdPlaybackRate: n });
  };

  return (
    <>
      <Section
        first
        anchor="watch-page"
        title="Watch page"
        hidden={
          !match(
            "watch page",
            "sidebar",
            "under the video",
            "beside",
            "below",
            "next part",
            "series",
            "undownloaded",
            "show undownloaded",
            "channel feed",
            "stream quality",
            "resolution",
            "720p",
            "1080p",
            "4k",
            "streaming",
            "description",
            "related videos",
            "live chat",
            "chat replay",
            "chat position",
            "autoplay",
            "ambient light",
            "theater",
            "glow",
            "ambilight"
          )
        }
      >
        <div className="space-y-4">
          <SettingRow
            title="Show description"
            hidden={!!q && !match("description", "watch page")}
            control={
              <Toggle
                checked={settings.showDescription}
                onChange={() =>
                  update({
                    showDescription: !settings.showDescription,
                  })
                }
              />
            }
          />
          <SettingRow
            title="Show related videos in sidebar"
            hidden={!!q && !match("related videos", "sidebar")}
            control={
              <Toggle
                checked={settings.showRelatedVideos}
                onChange={() =>
                  update({
                    showRelatedVideos: !settings.showRelatedVideos,
                  })
                }
              />
            }
          />
          <SettingRow
            title="Show live chat"
            description="A livestream's chat beside the video: live now, or replayed in step with a past stream. Read from YouTube while you watch, never saved."
            hidden={!!q && !match("live chat", "chat replay", "stream")}
            control={
              <Toggle
                checked={settings.showChatReplay}
                onChange={() =>
                  update({
                    showChatReplay: !settings.showChatReplay,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="chat-position"
            title="Live chat position"
            description="Beside the video or under it, in standard view and theater. Fit window keeps it beside the picture; on a phone it stays under the video."
            hidden={
              !!q &&
              !match(
                "live chat",
                "chat position",
                "under the video",
                "beside",
                "below"
              )
            }
            control={
              <ThemedSelect
                aria-label="Live chat position"
                value={settings.chatPosition}
                options={CHAT_POSITION_OPTIONS}
                onChange={(value) =>
                  update({ chatPosition: value as ChatPosition })
                }
                className="w-full min-w-40 max-w-56"
              />
            }
          />
          <SettingRow
            title="Autoplay related"
            description="When a video ends and the queue is empty, count down and play the next part of a series, or else a related video. Also available in the player controls."
            hidden={!!q && !match("autoplay related", "next part", "series")}
            control={
              <Toggle
                checked={settings.autoplayRelated}
                onChange={() =>
                  update({
                    autoplayRelated: !settings.autoplayRelated,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="ambient-light"
            title="Ambient light"
            description="In theater mode, the page around the player glows faintly with the colors of the picture. Not on phones, light themes or with reduced transparency."
            hidden={
              !!q && !match("ambient light", "theater", "glow", "ambilight")
            }
            control={
              <Toggle
                checked={settings.ambientLight}
                onChange={() =>
                  update({
                    ambientLight: !settings.ambientLight,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="show-undownloaded"
            title="Show undownloaded on channel pages"
            description="When browsing a channel, include uploads that are not yet in your library. Turn off to show only downloaded videos."
            hidden={
              !!q &&
              !match("undownloaded", "channel", "feed", "show undownloaded")
            }
            control={
              <Toggle
                checked={settings.showUndownloadedOnChannel}
                onChange={() =>
                  update({
                    showUndownloadedOnChannel:
                      !settings.showUndownloadedOnChannel,
                  })
                }
              />
            }
          />
          <SettingRow
            anchor="stream-quality"
            title="Default stream quality"
            hidden={
              !!q &&
              !match(
                "stream quality",
                "resolution",
                "4k",
                "1080p",
                "720p",
                "streaming"
              )
            }
            control={
              <ThemedSelect
                aria-label="Default stream quality"
                value={settings.defaultStreamQuality}
                options={STREAM_QUALITY_OPTIONS.map((o) => ({
                  value: o.value,
                  label: o.label,
                }))}
                onChange={(value) =>
                  update({
                    defaultStreamQuality: value as StreamQuality,
                  })
                }
                className="w-full min-w-40 max-w-56"
              />
            }
          />
        </div>
      </Section>

      <Section
        anchor="preview-on-hover"
        title="Autoplay previews on hover"
        hidden={
          !match(
            "thumbnail previews",
            "mute",
            "audio",
            "sound",
            "desktop",
            "mobile",
            "hover preview",
            "preview on hover",
            "autoplay previews",
            "centered",
            "card preview"
          )
        }
        action={
          <Toggle
            label="Autoplay previews on hover"
            checked={settings.previewOnHover}
            onChange={() =>
              update({ previewOnHover: !settings.previewOnHover })
            }
          />
        }
      />

      <Section
        anchor="subtitle-size"
        title="Subtitle size"
        hidden={!match("subtitles", "caption", "size")}
      >
        <div className="flex flex-wrap gap-2">
          {SUBTITLE_SIZES.map((opt) => (
            <Chip
              key={opt.value}
              active={settings.subtitleSize === opt.value}
              onClick={() => update({ subtitleSize: opt.value })}
            >
              {opt.label}
            </Chip>
          ))}
        </div>
      </Section>

      <SponsorBlockSection />

      <Section
        anchor="playback-speed"
        title="Default playback speed"
        hidden={!match("playback speed", "speed", "default")}
      >
        <div className="flex flex-wrap gap-2">
          {SPEED_STEPS.map((s) => (
            <Chip
              key={s}
              active={settings.defaultPlaybackRate === s}
              onClick={() => update({ defaultPlaybackRate: s })}
              className="tabular-nums"
            >
              {s}x
            </Chip>
          ))}
        </div>
      </Section>

      <Section
        anchor="hold-speed"
        title="Hold-click speed"
        hidden={
          !match("hold", "hold-click", "hold speed", "click to hold", "speed")
        }
        action={
          <span className="flex items-center gap-2">
            <input
              type="number"
              min={0.25}
              max={16}
              step={0.05}
              inputMode="decimal"
              aria-label="Hold-click playback speed"
              value={holdDraft}
              onChange={(e) => setHoldDraft(e.target.value)}
              onBlur={(e) => commitHoldRate(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.currentTarget.blur();
                }
              }}
              className={`${INPUT_COMPACT} tabular-nums`}
            />
            <span className="text-sm text-gray-400">x</span>
          </span>
        }
      />

      <Section
        anchor="offline-mode"
        title="Offline mode"
        description={
          offlineMode && !net.manual
            ? "On automatically: the server can’t be reached. Turn off to retry now."
            : net.reconnecting
              ? "Connecting…"
              : "Only show videos that have been saved for offline playback."
        }
        hidden={
          !match(
            "offline mode",
            "go offline",
            "connection",
            "airplane",
            "reconnect"
          )
        }
        action={
          <Toggle
            label="Offline mode"
            checked={offlineMode}
            disabled={net.reconnecting}
            onChange={() =>
              offlineMode
                ? void connectivity.reconnect()
                : connectivity.goOffline()
            }
          />
        }
      />

      <HotkeysSection />
    </>
  );
}
