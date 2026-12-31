import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import { CSRF_HEADERS, expect, openNav, test, videoCard } from "./fixtures";
import { H264_MKV } from "./library-media";
import { appDownloads } from "./runtime";

// page.route cannot intercept <video> media requests, so these specs change the
// seeded file on disk (e2e/serve.py's downloads dir) and restore it afterwards.
const file = path.join(appDownloads, "Northwind/2024/Paper Kites.mp4");
const cedar = path.join(appDownloads, "Northwind/2024/Cedar Notes.mp4");
let original: Buffer;
let cedarOriginal: Buffer;

test.beforeEach(() => {
  original = fs.readFileSync(file);
  cedarOriginal = fs.readFileSync(cedar);
});

test.afterEach(() => {
  fs.writeFileSync(file, original);
  fs.writeFileSync(cedar, cedarOriginal);
});

const missingFile = (page: Page) => page.locator("[data-horde='missing-file']");

// The seeded videos have no recorded codec, so a failing original is a candidate
// for the "couldn't play" compat gate. Only a file the server serves may be
// blamed on the device.
test("a missing original says so and what can be done, not the compat gate", async ({
  page,
}) => {
  fs.renameSync(file, `${file}.renamed`);
  try {
    await page.goto("/");
    await videoCard(page, "Paper Kites").first().click();
    const panel = missingFile(page);
    await expect(panel).toContainText(
      "This video's file isn't on this server."
    );
    await expect(panel).toContainText("Northwind/2024/Paper Kites.mp4");
    await expect(panel).toContainText("can't be downloaded again");
    await expect(page.getByText("Check your connection")).toHaveCount(0);
    await expect(page.getByText(/This device couldn.t play/)).toHaveCount(0);
    await expect(page.locator("video")).toHaveCount(0);
  } finally {
    fs.renameSync(`${file}.renamed`, file);
  }

  // Put back, it plays the next time it is opened.
  await openNav(page, "Home");
  await videoCard(page, "Paper Kites").first().click();
  await expect
    .poll(() =>
      page
        .locator("video")
        .first()
        .evaluate((v: HTMLVideoElement) => v.duration)
    )
    .toBeGreaterThan(16);
  await expect(missingFile(page)).toHaveCount(0);
});

test("a video whose file was deleted can be downloaded again", async ({
  page,
}) => {
  fs.rmSync(cedar);
  await page.goto("/");
  await videoCard(page, "Cedar Notes").first().click();

  const panel = missingFile(page);
  await expect(panel).toContainText("This video's file isn't on this server.");
  await panel.getByRole("button", { name: "Download again" }).click();
  await expect(
    page.getByText("Downloading it again", { exact: false })
  ).toBeVisible();
});

test("a file deleted while it plays in the mini player ends with a word", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Paper Kites").first().click();
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.duration))
    .toBeGreaterThan(16);
  await openNav(page, "Home");
  await expect(page.locator(".player-mini")).toBeVisible();

  fs.rmSync(file);
  // The clip is short enough to be in the browser's cache already: ask anew,
  // as it does for the next part of a longer one.
  await video.evaluate((v: HTMLVideoElement) => {
    v.src = `${v.src}&next=1`;
  });

  await expect(
    page.getByText("“Paper Kites” stopped: its file isn't on this server.")
  ).toBeVisible();
  await expect(page.locator(".player-mini")).toHaveCount(0);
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
