import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { CSRF_HEADERS, expect, openNav, test, videoCard } from "./fixtures";
import { appDownloads } from "./runtime";

// How a library video gets going: what the player shows and saves between
// opening a video and its first moving frame.

async function idOf(page: Page, title: string): Promise<number> {
  const { items } = await (await page.request.get("/api/videos")).json();
  return items.find((v: { title: string }) => v.title === title).id as number;
}

/** Leave `title` playing in the mini player, back on Home. */
async function playInMiniPlayer(page: Page, title: string) {
  await page.goto("/");
  await videoCard(page, title).first().click();
  const video = page.locator("video:not([data-horde='card-preview'])");
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThan(0.5);
  await openNav(page, "Home");
  await expect(videoCard(page, title).first()).toBeVisible();
  return video;
}

/** The positions this page saves for a video, as they are sent. */
function savedPositions(page: Page, videoId: number): number[] {
  const saved: number[] = [];
  page.on("request", (req) => {
    if (new URL(req.url()).pathname === `/api/videos/${videoId}/progress`)
      saved.push((req.postDataJSON() as { position_sec: number }).position_sec);
  });
  return saved;
}

/** Saves are throttled; leaving the page sends the one that is waiting. */
async function sendUnsavedPosition(page: Page) {
  await page.evaluate(() => window.dispatchEvent(new Event("pagehide")));
  await page.waitForTimeout(200);
}

test("a video that cannot play keeps its place and is not a watch", async ({
  page,
}) => {
  const paper = await idOf(page, "Paper Kites");
  const place = async () => {
    const v = await (await page.request.get(`/api/videos/${paper}`)).json();
    return { sec: v.last_position_sec, at: v.last_watched_at };
  };
  await page.request.patch(`/api/videos/${paper}/progress`, {
    headers: CSRF_HEADERS,
    data: { position_sec: 8 },
  });
  const before = await place();
  expect(before.sec).toBe(8);

  const file = path.join(appDownloads, "Northwind/2024/Paper Kites.mp4");
  const original = fs.readFileSync(file);
  fs.writeFileSync(file, Buffer.alloc(4096, 7));
  try {
    await playInMiniPlayer(page, "Aurora Drift");
    const saved = savedPositions(page, paper);
    await videoCard(page, "Paper Kites").first().click();
    await expect(page.getByText(/This device couldn.t play/)).toBeVisible();
    await sendUnsavedPosition(page);
    expect(saved).toEqual([]);
    expect(await place()).toEqual(before);
  } finally {
    fs.writeFileSync(file, original);
  }
});
