import { expect, test } from "./fixtures";
import { H264_MEDIA } from "./stream-media";
import type { Page } from "@playwright/test";

/**
 * The quality a stream starts at. It goes by the higher of Horde's own last
 * measurement and the browser's guess, and a first segment that is all but in
 * is played even when the player changes its mind: throwing it away for
 * another made a start take twice as long.
 *
 * Two qualities of the tiny clip, told apart by the folder their files are
 * asked from.
 */
const MPD = `<?xml version="1.0" encoding="utf-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"
  profiles="urn:mpeg:dash:profile:isoff-live:2011"
  mediaPresentationDuration="PT6.0S" minBufferTime="PT2.0S">
  <Period id="0" start="PT0.0S">
    <AdaptationSet id="0" contentType="video" segmentAlignment="true"
      mimeType="video/mp4" codecs="avc1.42c00a">
      <Representation id="hi" bandwidth="4000000" width="1920" height="1080">
        <SegmentTemplate timescale="1000000" duration="2000000"
          initialization="hi/init.mp4" media="hi/seg-$Number$.m4s" startNumber="1"/>
      </Representation>
      <Representation id="lo" bandwidth="400000" width="640" height="360">
        <SegmentTemplate timescale="1000000" duration="2000000"
          initialization="lo/init.mp4" media="lo/seg-$Number$.m4s" startNumber="1"/>
      </Representation>
    </AdaptationSet>
  </Period>
</MPD>`;

const STREAM_URL = "https://video.example.test/watch?v=startq001";
const META = {
  id: "startq001",
  title: "Ridge at dawn",
  channel: "Test Channel",
  channel_url: null,
  description: "",
  duration: 6,
  thumbnail_url: null,
  source_url: STREAM_URL,
  library_video_id: null,
  subtitles: [],
  available_presets: [],
  view_count: 1,
  is_live: false,
};

/** An MP4 box players skip: makes a tiny segment as heavy as a real one. */
function padding(bytes: number): Buffer {
  const box = Buffer.alloc(bytes);
  box.writeUInt32BE(bytes, 0);
  box.write("free", 4, "latin1");
  return box;
}

/**
 * Open the stream on a browser that guesses `guess` Mbit/s for its line and
 * remembers `measured` bit/s from the last stream; segments weigh 300 KB and
 * take `segmentMs`. Returns the segments asked for so far.
 */
async function openStream(
  page: Page,
  {
    guess,
    measured,
    segmentMs = 0,
  }: { guess: number; measured: number; segmentMs?: number }
) {
  const segments: string[] = [];
  await page.addInitScript(
    ([downlink, bps]) => {
      Object.defineProperty(NetworkInformation.prototype, "downlink", {
        get: () => downlink,
      });
      localStorage.setItem("horde.abr-bandwidth.v1", String(bps));
    },
    [guess, measured]
  );
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({ json: META })
  );
  await page.route(/\/api\/preview\/manifest\?/, (route) =>
    route.fulfill({ contentType: "application/dash+xml", body: MPD })
  );
  await page.route(/\/(hi|lo)\/(init\.mp4|seg-\d\.m4s)$/, async (route) => {
    const [folder, name] = new URL(route.request().url()).pathname
      .split("/")
      .slice(-2);
    const media = Buffer.from(H264_MEDIA[name], "base64");
    if (name === "init.mp4") {
      return route.fulfill({ contentType: "video/mp4", body: media });
    }
    segments.push(`${folder}/${name}`);
    await new Promise((resolve) => setTimeout(resolve, segmentMs));
    return route.fulfill({
      contentType: "video/mp4",
      body: Buffer.concat([media, padding(300_000)]),
    });
  });
  await page.goto(`/watch?url=${encodeURIComponent(STREAM_URL)}`);
  return segments;
}

const ALL = ["seg-1.m4s", "seg-2.m4s", "seg-3.m4s"];

test("a browser that guesses low does not hold a stream's start down", async ({
  page,
}) => {
  const segments = await openStream(page, { guess: 1.75, measured: 8_000_000 });
  await expect.poll(() => segments.length).toBeGreaterThan(0);
  expect(segments[0]).toBe("hi/seg-1.m4s");
});

test("a first segment that is in is played, also when the quality changes", async ({
  page,
}) => {
  // 300 KB in 0.8 s reads as 3 Mbit/s, below what the 4 Mbit/s quality needs.
  const segments = await openStream(page, {
    guess: 10,
    measured: 8_000_000,
    segmentMs: 800,
  });
  await expect
    .poll(() => segments.some((s) => s.endsWith("seg-3.m4s")))
    .toBe(true);
  expect(segments[0]).toBe("hi/seg-1.m4s");
  // Each part of the video was asked for once, at one quality or the other.
  expect(segments.map((s) => s.split("/")[1])).toEqual(ALL);
});

test("a low measurement does not hold a stream's start down either", async ({
  page,
}) => {
  const segments = await openStream(page, { guess: 10, measured: 1_000_000 });
  await expect.poll(() => segments.length).toBeGreaterThan(0);
  expect(segments[0]).toBe("hi/seg-1.m4s");
});

test("a line that both say is slow starts low", async ({ page }) => {
  const segments = await openStream(page, { guess: 1, measured: 1_000_000 });
  await expect.poll(() => segments.length).toBeGreaterThan(0);
  expect(segments[0]).toBe("lo/seg-1.m4s");
});
