import type { Page } from "@playwright/test";
import { expectNoSeriousViolations } from "./axe";
import { CSRF_HEADERS, expect, settled, test } from "./fixtures";
import { H264_MEDIA } from "./stream-media";

/** Record a watch of a video played without downloading (cleaned up by the test). */
async function streamWatch(page: Page, id: string, title: string) {
  const resp = await page.request.post("/api/discover/history", {
    headers: CSRF_HEADERS,
    data: {
      url: `https://www.youtube.com/watch?v=${id}`,
      title,
      channel: "Stream Channel",
      position_sec: 120,
      duration_sec: 600,
    },
  });
  expect(resp.ok()).toBeTruthy();
}

const card = (page: Page, key: string) =>
  page.locator(`[data-history-key="${key}"]`);

test("streamed videos are in History and can be removed from it", async ({
  page,
}) => {
  await streamWatch(page, "histstream1", "A streamed documentary");
  await page.goto("/history");
  const entry = card(page, "histstream1");
  await expect(entry).toBeVisible();
  await expect(entry.getByText("· Streamed", { exact: true })).toBeVisible();
  // Library watches are still there, as library cards.
  await expect(
    page.locator("[data-horde='video-card']", { hasText: "Aurora Drift" })
  ).toBeVisible();

  await entry.hover();
  const options = entry.getByRole("button", {
    name: "History options for A streamed documentary",
  });
  // The two buttons over the thumbnail have a corner each.
  const menuBox = (await options.boundingBox())!;
  const queueBox = (await entry
    .getByRole("button", { name: "+ Queue" })
    .boundingBox())!;
  expect(menuBox.x + menuBox.width).toBeLessThan(queueBox.x);
  await options.click();
  await page.getByRole("menuitem", { name: "Remove from history" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Remove “A streamed documentary” from your history?",
  });
  await expect(dialog).toContainText("cannot be undone");
  await dialog.getByRole("button", { name: "Remove" }).click();
  await expect(entry).toHaveCount(0);
  await expect(dialog).toHaveCount(0);
  await settled(page);
  await page.reload();
  await expect(card(page, "histstream1")).toHaveCount(0);
});

test("select several watches to keep them out of recommendations or remove them", async ({
  page,
}) => {
  await streamWatch(page, "histpicked1", "First picked stream");
  await streamWatch(page, "histpicked2", "Second picked stream");
  await page.goto("/history");
  await page.getByRole("button", { name: "Select" }).click();
  const bar = page.locator('[data-horde="history-bulk-bar"]');
  await expect(bar).toBeVisible();
  await page
    .getByRole("button", { name: "Select First picked stream" })
    .click();
  await page
    .getByRole("button", { name: "Select Second picked stream" })
    .click();
  await expect(bar).toContainText("2 of");
  await expectNoSeriousViolations(page, "history select", "main");

  await bar
    .getByRole("button", { name: "Don't use for recommendations" })
    .click();
  // Kept, faded and marked.
  await expect(bar).toHaveCount(0);
  const first = card(page, "histpicked1");
  await expect(first.getByText("Not used for recommendations")).toBeVisible();
  await expect(first.locator(".opacity-50")).toHaveCount(1);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(first.getByText("Not used for recommendations")).toHaveCount(0);

  // A whole day at once, then remove.
  await page.getByRole("button", { name: "Select" }).click();
  await page.getByRole("button", { name: "Select day" }).first().click();
  await expect(
    page.getByRole("button", { name: "Select First picked stream" })
  ).toHaveAttribute("aria-pressed", "true");
  // Only our two: unselect the rest of the day.
  await page.getByRole("button", { name: "Unselect day" }).first().click();
  await page
    .getByRole("button", { name: "Select First picked stream" })
    .click();
  await page
    .getByRole("button", { name: "Select Second picked stream" })
    .click();
  await bar.getByRole("button", { name: "Remove from history" }).click();
  await page
    .getByRole("dialog", { name: "Remove 2 videos from your history?" })
    .getByRole("button", { name: "Remove" })
    .click();
  await expect(card(page, "histpicked1")).toHaveCount(0);
  await expect(card(page, "histpicked2")).toHaveCount(0);
});

test("streams left part-way and YouTube views join Continue watching on Recommended", async ({
  page,
}) => {
  await page.route(/\/api\/history\/continue-youtube$/, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "ytrecent001",
            url: "https://www.youtube.com/watch?v=ytrecent001",
            title: "Watched on the phone yesterday",
            channel: "Phone Channel",
          },
        ],
        next_cursor: null,
      },
    })
  );
  await page.route(/\/api\/history\/continue-streams$/, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: "streamleft1",
            url: "https://www.youtube.com/watch?v=streamleft1",
            title: "Streamed halfway last night",
            channel: "Stream Channel",
            duration: 3600,
            position_sec: 1800,
            last_watched_at: new Date().toISOString(),
          },
        ],
        next_cursor: null,
      },
    })
  );
  await page.goto("/");
  // The Library tab's row is library videos only.
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
  await expect(page.getByText("Watched on the phone yesterday")).toHaveCount(0);
  await expect(page.getByText("Streamed halfway last night")).toHaveCount(0);

  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  const stream = page.locator("[data-continue-stream='streamleft1']");
  await expect(stream.getByText("Streamed halfway last night")).toBeVisible();
  await expect(stream.locator("a").first()).toHaveAttribute(
    "href",
    /\/watch\?url=.*streamleft1/
  );
  // Watched just now, so it leads the row, ahead of the library's videos.
  const shelf = page.locator("section", {
    has: page.getByRole("heading", { name: "Continue watching" }),
  });
  await expect(
    shelf.locator("[data-horde='video-card']").first()
  ).toBeVisible();
  await expect(shelf.locator(".flex.gap-4 > div").first()).toHaveAttribute(
    "data-continue-stream",
    "streamleft1"
  );
  const row = page.locator("[data-continue-youtube='ytrecent001']");
  await expect(row).toBeVisible();
  await expect(row.getByText("Watched on YouTube")).toBeVisible();
  await row.hover();
  await row
    .getByRole("button", { name: "Remove from continue watching" })
    .click();
  await expect(row).toHaveCount(0);
  await page.reload();
  await expect(stream).toBeVisible();
  await expect(page.getByText("Watched on the phone yesterday")).toHaveCount(0);
});

const LIVE_PLAYLIST = `#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:2
#EXT-X-PLAYLIST-TYPE:VOD
#EXT-X-MAP:URI="init.mp4"
#EXTINF:2.0,
seg-1.m4s
#EXTINF:2.0,
seg-2.m4s
#EXTINF:2.0,
seg-3.m4s
#EXT-X-ENDLIST`;

/** Two minutes of recording: the 6 s clip as twenty periods in a row. */
const RECORDING_MPD = `<?xml version="1.0" encoding="utf-8"?>
<MPD xmlns="urn:mpeg:dash:schema:mpd:2011" type="static"
  profiles="urn:mpeg:dash:profile:isoff-live:2011"
  mediaPresentationDuration="PT120.0S" minBufferTime="PT2.0S">
${Array.from(
  { length: 20 },
  (_, i) => `  <Period id="${i}" start="PT${i * 6}.0S" duration="PT6.0S">
    <AdaptationSet id="0" contentType="video" segmentAlignment="true">
      <Representation id="0" mimeType="video/mp4" codecs="avc1.42c00a"
        bandwidth="20000" width="160" height="90">
        <SegmentTemplate timescale="1000000" duration="2000000"
          initialization="init.mp4" media="seg-$Number$.m4s" startNumber="1"/>
      </Representation>
    </AdaptationSet>
  </Period>`
).join("\n")}
</MPD>`;

/**
 * A broadcast that plays in the page: live at first, and its two-minute
 * recording once `live` is cleared. `libraryId` says it has been downloaded.
 */
async function mockBroadcast(page: Page, id: string) {
  const url = `https://www.youtube.com/watch?v=${id}`;
  const state = {
    live: true,
    libraryId: null as number | null,
    watchPath: `/watch?url=${encodeURIComponent(url)}`,
  };
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id,
        title: "On air now",
        channel: "Stream Channel",
        channel_url: null,
        description: "",
        duration: state.live ? null : 120,
        thumbnail_url: null,
        source_url: url,
        library_video_id: state.libraryId,
        subtitles: [],
        available_presets: [],
        view_count: 10,
        is_live: state.live,
      },
    })
  );
  await page.route(/\/api\/preview\/manifest\?/, (route) =>
    route.fulfill({ contentType: "application/dash+xml", body: RECORDING_MPD })
  );
  await page.route(/\/api\/preview\/(stream|related)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(
    new RegExp(`/api/(live/${id}/(chat|variants)|comments/youtube/${id})\\b`),
    (route) =>
      route.fulfill({ status: 404, json: { detail: "none", code: "x" } })
  );
  await page.route(new RegExp(`/api/live/${id}/master\\.m3u8`), (route) =>
    route.fulfill({
      contentType: "application/vnd.apple.mpegurl",
      body: LIVE_PLAYLIST,
    })
  );
  await page.route(/\/(init\.mp4|seg-\d\.m4s)$/, (route) => {
    const name = new URL(route.request().url()).pathname.split("/").pop() ?? "";
    return route.fulfill({
      contentType: "video/mp4",
      body: Buffer.from(H264_MEDIA[name], "base64"),
    });
  });
  return state;
}

/**
 * Tune into the broadcast, leave it in the mini player until it ends, then
 * expand the mini player: that reads the details again, and the recording
 * plays by itself.
 */
async function watchLiveUntilItEnds(
  page: Page,
  broadcast: Awaited<ReturnType<typeof mockBroadcast>>
) {
  await page.goto(broadcast.watchPath);
  await expect(
    page.getByRole("heading", { name: "On air now", level: 1 })
  ).toBeVisible();
  // The quality button lists Shaka's variant ladder, so it proves a load.
  await expect(page.getByRole("button", { name: "Auto · 144p" })).toBeVisible();
  await page.getByRole("link", { name: "Home", exact: true }).first().click();
  const mini = page.locator(".player-mini");
  await expect(mini).toBeVisible();
  broadcast.live = false;
  await mini.hover();
  await mini.getByRole("button", { name: "Expand" }).click();
  return mini;
}

/** Play the recording up to `sec`, and return what the app saved of it. */
async function watchRecordingTo(page: Page, sec: number) {
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.duration))
    .toBeGreaterThan(100);
  const saved = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/discover/history") &&
      response.request().postDataJSON()?.position_sec >= sec
  );
  await video.evaluate(async (v: HTMLVideoElement, to) => {
    const noted = new Promise((resolve) =>
      v.addEventListener("timeupdate", resolve, { once: true })
    );
    v.currentTime = to;
    await noted;
    // A position is sent every 30 s at most, and when the page is hidden.
    window.dispatchEvent(new Event("pagehide"));
  }, sec);
  const response = await saved;
  expect(response.ok()).toBe(true);
  return response.request().postDataJSON() as { began_live: boolean };
}

test("a broadcast watched live stays out of Continue watching", async ({
  page,
}) => {
  test.slow();
  const id = "livewatch01";
  const broadcast = await mockBroadcast(page, id);
  const continued = page.locator(`[data-continue-stream='${id}']`);

  try {
    await streamWatch(page, "vodwatch001", "A finished stream");
    await watchLiveUntilItEnds(page, broadcast);
    expect((await watchRecordingTo(page, 40)).began_live).toBe(true);
    // So does a reload of the page (or a tab the browser woke up), and a
    // recording downloaded meanwhile does not move it to the library copy.
    broadcast.libraryId = 987654;
    await page.reload();
    expect((await watchRecordingTo(page, 45)).began_live).toBe(true);
    await expect(page).toHaveURL(/\/watch\?url=/);
    broadcast.libraryId = null;

    await page.getByRole("link", { name: "Home", exact: true }).first().click();
    await expect(page.locator(".player-mini")).toBeVisible();
    await page.getByRole("tab", { name: "Recommended", exact: true }).click();
    await expect(
      page
        .locator("[data-continue-stream='vodwatch001']")
        .getByText("A finished stream")
    ).toBeVisible();
    await expect(continued).toHaveCount(0);

    // Opened as the finished stream it is by now, it counts like any other,
    // even with that playback still in the mini player.
    await page
      .getByRole("link", { name: "History", exact: true })
      .first()
      .click();
    await card(page, id).getByRole("link").first().click();
    // The page has read the details again and seen that the broadcast is over.
    // Until then the playback in the mini player simply goes on.
    await expect
      .poll(() =>
        page.evaluate(() => sessionStorage.getItem("horde.streamBeganLive"))
      )
      .toBeNull();
    expect((await watchRecordingTo(page, 50)).began_live).toBe(false);
    await page.goto("/");
    await page.getByRole("tab", { name: "Recommended", exact: true }).click();
    await expect(continued.getByText("On air now")).toBeVisible();
  } finally {
    await page.request.post("/api/history/watches/remove", {
      headers: CSRF_HEADERS,
      data: { keys: [id, "vodwatch001"] },
    });
  }
});

test("closing the player ends a playback that began live", async ({ page }) => {
  test.slow();
  const id = "liveclose01";
  const broadcast = await mockBroadcast(page, id);
  try {
    const mini = await watchLiveUntilItEnds(page, broadcast);
    expect((await watchRecordingTo(page, 40)).began_live).toBe(true);

    await page.getByRole("link", { name: "Home", exact: true }).first().click();
    await mini.hover();
    await mini.getByRole("button", { name: "Close" }).click();
    await expect(mini).toHaveCount(0);
    // Back on its page it starts as the finished stream it is.
    await page.goBack();
    expect((await watchRecordingTo(page, 45)).began_live).toBe(false);
  } finally {
    await page.request.post("/api/history/watches/remove", {
      headers: CSRF_HEADERS,
      data: { keys: [id] },
    });
  }
});
