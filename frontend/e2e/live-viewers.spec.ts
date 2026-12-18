import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

/**
 * How many watch a live broadcast, under its player. The broadcast and its
 * counts are mocked; nothing reaches YouTube.
 */

const ID = "liveviewer1";
const STREAM_URL = `https://www.youtube.com/watch?v=${ID}`;

/** A live broadcast whose viewer count answers each read with the next count. */
async function openLive(page: Page, counts: (number | null)[]) {
  let reads = 0;
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: ID,
        title: "On air now",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: null,
        thumbnail_url: null,
        source_url: STREAM_URL,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 31337,
        is_live: true,
      },
    })
  );
  await page.route(/\/api\/live\/[^/]+\/(master|v|seg|chat)\b/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(
    /\/api\/preview\/(manifest|stream|subtitles|related)\?/,
    (route) =>
      route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(new RegExp(`/api/live/${ID}/viewers$`), (route) => {
    const viewers = counts[Math.min(reads, counts.length - 1)];
    reads += 1;
    return route.fulfill({ json: { viewers } });
  });
  await page.clock.install();
  await page.goto(`/watch?url=${encodeURIComponent(STREAM_URL)}`);
  return () => reads;
}

test("a live broadcast shows how many watch it, rolling to each new count", async ({
  page,
}) => {
  // Long enough to see the wheels mid-roll.
  await page.addInitScript(() => {
    document.addEventListener("DOMContentLoaded", () => {
      const style = document.createElement("style");
      style.textContent =
        ".rolling-digit[data-moving] .rolling-digit__wheel::before { transition-duration: 5s !important; }";
      document.head.append(style);
    });
  });
  const reads = await openLive(page, [9776, 9801]);
  const count = page.locator('[data-horde="live-viewers"]');
  await expect(count).toHaveText("9,776 watching");
  // Screen readers get the whole number, not one box per digit ("9 , 7 7 6").
  expect(await count.ariaSnapshot()).toContain("9,776 watching");
  // The total views say less than the live count while it is live.
  await expect(page.getByText("31.3K views")).toHaveCount(0);
  // Still on first show.
  await expect(count.locator(".rolling-digit[data-moving]")).toHaveCount(0);

  await page.clock.fastForward(16_000);
  await expect.poll(reads).toBeGreaterThan(1);
  // The text is the new count at once; only the changed digits roll to it.
  await expect(count).toHaveText("9,801 watching");
  await expect(count.locator(".rolling-digit[data-moving]")).toHaveCount(3);
  // Review finding: each wheel's column hung below its digit and could add
  // blank scrolling at the end of a page.
  const overhang = await count
    .locator(".rolling-digit")
    .evaluateAll((digits) =>
      Math.max(...digits.map((d) => d.scrollHeight - d.clientHeight))
    );
  expect(overhang).toBeLessThanOrEqual(0);
});

test("a broadcast that ended stops showing a count", async ({ page }) => {
  const reads = await openLive(page, [420, null]);
  const count = page.locator('[data-horde="live-viewers"]');
  await expect(count).toHaveText("420 watching");
  await page.clock.fastForward(16_000);
  await expect.poll(reads).toBeGreaterThan(1);
  await expect(count).toHaveCount(0);
  // Without a live count, the total views are shown again.
  await expect(page.getByText("31.3K views")).toBeVisible();
});
