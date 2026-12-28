import { expect, test } from "./fixtures";
import { H264_MEDIA } from "./stream-media";
import type { Page } from "@playwright/test";

/**
 * A stream's comments, related videos and download sizes are asked for once
 * it can play (or has failed to load), not while it is starting: the server
 * that answers them is the one building the stream and passing on its first
 * segments.
 */
const STREAM_URL = "https://www.youtube.com/watch?v=strtreq0001";
const WATCH = `/watch?url=${encodeURIComponent(STREAM_URL)}`;

const MPD = `<?xml version="1.0" encoding="utf-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"
  profiles="urn:mpeg:dash:profile:isoff-live:2011"
  mediaPresentationDuration="PT6.0S" minBufferTime="PT2.0S">
  <Period id="0" start="PT0.0S">
    <AdaptationSet id="0" contentType="video" segmentAlignment="true">
      <Representation id="0" mimeType="video/mp4" codecs="avc1.42c00a"
        bandwidth="20000" width="160" height="90">
        <SegmentTemplate timescale="1000000" duration="2000000"
          initialization="init.mp4" media="seg-$Number$.m4s" startNumber="1"/>
      </Representation>
    </AdaptationSet>
  </Period>
</MPD>`;

const SIDE =
  /\/api\/(comments\/youtube\/|preview\/related\?|downloads\/preview\?)/;

/** Serve the stream with its media held until `release` is called; returns
 * the side requests made so far and the release. */
async function holdStream(page: Page, media: "plays" | "fails") {
  const side: string[] = [];
  page.on("request", (request) => {
    const match = SIDE.exec(request.url());
    if (match) side.push(match[1]);
  });
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "strtreq0001",
        title: "Harbour at noon",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: 6,
        thumbnail_url: null,
        source_url: STREAM_URL,
        library_video_id: null,
        subtitles: [],
        available_presets: ["720p"],
        view_count: 10,
      },
    })
  );
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } })
  );
  await page.route(/\/api\/comments\/youtube\/strtreq0001\?/, (route) =>
    route.fulfill({
      json: { status: "ok", total_count: 0, items: [], next_limit: null },
    })
  );
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/preview\/(manifest|stream)\?/, async (route) => {
    await held;
    if (media === "fails") {
      return route.fulfill({
        status: 404,
        json: { detail: "gone", code: "x" },
      });
    }
    if (route.request().url().includes("/manifest?")) {
      return route.fulfill({ contentType: "application/dash+xml", body: MPD });
    }
    return route.fulfill({ status: 404 });
  });
  await page.route(/\/(init\.mp4|seg-\d\.m4s)$/, (route) => {
    const name = new URL(route.request().url()).pathname.split("/").pop() ?? "";
    const body = H264_MEDIA[name];
    if (!body) return route.fulfill({ status: 404 });
    return route.fulfill({
      contentType: "video/mp4",
      body: Buffer.from(body, "base64"),
    });
  });
  return { side, release };
}

for (const media of ["plays", "fails"] as const) {
  test(`a stream that ${media} asks for its comments and related videos after starting`, async ({
    page,
  }) => {
    const { side, release } = await holdStream(page, media);
    const manifestAsked = page.waitForRequest(/\/api\/preview\/manifest\?/);
    await page.goto(WATCH);
    await expect(
      page.getByRole("heading", { name: "Harbour at noon", level: 1 })
    ).toBeVisible();
    await manifestAsked;
    // The details are shown and the player is waiting on its manifest: the
    // page has had every chance to ask for the rest, and has not.
    await page.waitForTimeout(500);
    expect(side).toEqual([]);

    release();
    await expect
      .poll(() => [...new Set(side)].sort())
      .toEqual(["comments/youtube/", "downloads/preview?", "preview/related?"]);
  });
}

test("the player's code loads while the stream's details are looked up", async ({
  page,
}) => {
  await holdStream(page, "plays");
  let answer!: () => void;
  const asked = new Promise<void>((resolve) => (answer = resolve));
  // The lookup is the long wait of a start: it never ends here.
  await page.route(/\/api\/preview\/meta\?/, async (route) => {
    await asked;
    await route.abort();
  });
  const code = page.waitForRequest(/shaka-player\.dash-[^/]*\.js$/);
  await page.goto(WATCH);
  await code;
  answer();
});
