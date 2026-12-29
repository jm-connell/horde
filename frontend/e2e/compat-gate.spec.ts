import fs from "node:fs";
import path from "node:path";
import { CSRF_HEADERS, expect, test, videoCard } from "./fixtures";
import { H264_MKV } from "./library-media";
import { appDownloads } from "./runtime";

// page.route cannot intercept <video> media requests, so these specs change the
// seeded file on disk (e2e/serve.py's downloads dir) and restore it afterwards.
const file = path.join(appDownloads, "Northwind/2024/Paper Kites.mp4");
let original: Buffer;

test.beforeEach(() => {
  original = fs.readFileSync(file);
});

test.afterEach(() => {
  fs.writeFileSync(file, original);
});

// The seeded videos have no recorded codec, so a failing original is a candidate
// for the "couldn't play" compat gate. Only a file the server serves may be
// blamed on the device.
test("a missing original shows a playback error, not the compat gate", async ({
  page,
}) => {
  fs.rmSync(file);
  await page.goto("/");
  await videoCard(page, "Paper Kites").first().click();
  await expect(page.getByText("This video could not be played")).toBeVisible();
  await expect(page.getByText(/This device couldn.t play/)).toHaveCount(0);
});

test("an original the browser cannot decode shows the compat gate", async ({
  page,
}) => {
  fs.writeFileSync(file, Buffer.alloc(4096, 7));
  await page.goto("/");
  await videoCard(page, "Paper Kites").first().click();
  await expect(page.getByText(/This device couldn.t play/)).toBeVisible();
  await expect(page.getByText("This video could not be played")).toHaveCount(0);
});

// Chromium answers "no" for H.264 in WebM, which is what an .mkv was taken for,
// though it plays it.
test("an H.264 .mkv plays without asking for a copy", async ({ page }) => {
  const mkv = path.join(appDownloads, "Northwind/2024/Pier at noon.mkv");
  fs.writeFileSync(mkv, H264_MKV);
  try {
    const scan = await page.request.post("/api/review/scan", {
      headers: CSRF_HEADERS,
    });
    expect(scan.ok()).toBeTruthy();
    const { items } = await (await page.request.get("/api/review")).json();
    const video = items.find(
      (v: { title: string }) => v.title === "Pier at noon"
    );
    expect(video).toMatchObject({
      vcodec: "h264",
      codec_string: expect.stringMatching(/^avc1/),
    });

    await page.goto(`/watch/${video.id}`);

    await expect
      .poll(() =>
        page
          .locator("video")
          .first()
          .evaluate((v: HTMLVideoElement) => v.videoWidth && v.currentTime)
      )
      .toBeGreaterThan(0);
    await expect(page.getByText(/This device can.t decode/)).toHaveCount(0);
  } finally {
    fs.rmSync(mkv);
  }
});

// A phone can lose its decoder for a moment (a call, the app in the background)
// part-way through a file it was playing fine. That says nothing about the codec.
test("a decode error after the original has played reloads it at the playhead", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Paper Kites").first().click();
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.duration))
    .toBeGreaterThan(16);
  await video.evaluate((v: HTMLVideoElement) => {
    v.pause();
    v.currentTime = 8;
  });
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBe(8);

  await video.evaluate((v: HTMLVideoElement) => {
    v.addEventListener("loadedmetadata", () => (v.dataset.reloaded = "1"), {
      once: true,
    });
    Object.defineProperty(v, "error", {
      configurable: true,
      get: () => ({ code: MediaError.MEDIA_ERR_DECODE }),
    });
    v.dispatchEvent(new Event("error"));
    delete (v as { error?: unknown }).error;
  });

  await expect(video).toHaveAttribute("data-reloaded", "1");
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
    .toBeGreaterThanOrEqual(8);
  await expect(page.getByText(/This device couldn.t play/)).toHaveCount(0);
  await expect(page.getByText("This video could not be played")).toHaveCount(0);
});
