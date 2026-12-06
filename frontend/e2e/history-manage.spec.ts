import type { Page } from "@playwright/test";
import { expectNoSeriousViolations } from "./axe";
import { CSRF_HEADERS, expect, test } from "./fixtures";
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
  await entry
    .getByRole("button", { name: "History options for A streamed documentary" })
    .click();
  await page.getByRole("menuitem", { name: "Remove from history" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Remove “A streamed documentary” from your history?",
  });
  await expect(dialog).toContainText("cannot be undone");
  await dialog.getByRole("button", { name: "Remove" }).click();
  await expect(entry).toHaveCount(0);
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

test("a broadcast watched live stays out of Continue watching", async ({
  page,
}) => {
  const id = "livewatch01";
  const url = `https://www.youtube.com/watch?v=${id}`;
  await page.clock.install();
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id,
        title: "On air now",
        channel: "Stream Channel",
        channel_url: null,
        description: "",
        duration: null,
        thumbnail_url: null,
        source_url: url,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 10,
        is_live: true,
      },
    })
  );
  await page.route(/\/api\/preview\/(manifest|stream|related)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(new RegExp(`/api/live/${id}/chat\\?`), (route) =>
    route.fulfill({ status: 404, json: { detail: "no chat", code: "x" } })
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

  try {
    const noted = page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/discover/history") &&
        response.request().postDataJSON()?.live === true
    );
    await page.goto(`/watch?url=${encodeURIComponent(url)}`);
    await expect(
      page.getByRole("heading", { name: "On air now", level: 1 })
    ).toBeVisible();
    // The quality button lists Shaka's variant ladder, so it proves a load.
    await expect(
      page.getByRole("button", { name: "Auto · 144p" })
    ).toBeVisible();
    // The clip is 6 s long: stand in for the progress of 24 s of playback.
    const video = page.locator("video").first();
    for (let i = 0; i < 9; i++) {
      await video.evaluate((v) => v.dispatchEvent(new Event("timeupdate")));
      await page.clock.fastForward(3000);
    }
    await video.evaluate((v) => v.dispatchEvent(new Event("timeupdate")));
    expect((await noted).ok()).toBe(true);

    // The broadcast ended and its recording played part-way, as it does when
    // the page loads it afterwards; so did a stream that was never live here.
    await streamWatch(page, id, "On air now");
    await streamWatch(page, "vodwatch001", "A finished stream");

    await page.goto("/");
    await page.getByRole("tab", { name: "Recommended", exact: true }).click();
    await expect(
      page
        .locator("[data-continue-stream='vodwatch001']")
        .getByText("A finished stream")
    ).toBeVisible();
    await expect(page.locator(`[data-continue-stream='${id}']`)).toHaveCount(0);
  } finally {
    await page.request.post("/api/history/watches/remove", {
      headers: CSRF_HEADERS,
      data: { keys: [id, "vodwatch001"] },
    });
  }
});
