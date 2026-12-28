import fs from "node:fs";
import path from "node:path";
import { devices, type Page } from "@playwright/test";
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

test.describe("on a phone", () => {
  test.use({
    viewport: { width: 390, height: 844 },
    userAgent: devices["Pixel 7"].userAgent,
    isMobile: true,
    hasTouch: true,
  });

  // Safari lets a page start a video with sound only shortly after a tap, so
  // one that takes a few seconds to load is refused. It then loads the first
  // frame and nothing more: no `canplay`, which is what ended the spinner.
  test("a video the browser will not start by itself offers Play", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const play = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function (this: HTMLMediaElement) {
        if (this.muted || window.event?.type === "click")
          return play.call(this);
        return Promise.reject(new DOMException("No tap", "NotAllowedError"));
      };
      for (const type of ["canplay", "canplaythrough"])
        window.addEventListener(
          type,
          (e) => {
            if ((e.target as HTMLMediaElement).paused)
              e.stopImmediatePropagation();
          },
          true
        );
    });
    await page.goto(`/watch/${await idOf(page, "Aurora Drift")}`);
    const video = page.locator("video").first();
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
      .toBeGreaterThanOrEqual(2);
    await page.getByRole("button", { name: "Play video" }).tap();
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(0.2);
  });

  // An iPhone went on downloading the preview for seconds after the video was
  // opened, ahead of the video itself.
  test("opening a video stops its card's preview from loading", async ({
    page,
  }) => {
    await page.goto("/");
    // The one in the list, not the small one under Continue watching.
    const card = videoCard(page, "Harbor Lights").last();
    // Without a mouse to hover with, the card mid-screen plays its preview.
    await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
    const preview = card.locator("[data-horde='card-preview']");
    await expect
      .poll(() => preview.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(0);
    const element = (await preview.elementHandle())!;
    await card.tap();
    await expect(page).toHaveURL(/\/watch\/\d+$/);
    await expect
      .poll(() =>
        element.evaluate((v) => ({
          attached: v.isConnected,
          empty:
            (v as HTMLVideoElement).networkState ===
            HTMLMediaElement.NETWORK_EMPTY,
        }))
      )
      .toEqual({ attached: false, empty: true });
  });
});

test.describe("on an iPhone", () => {
  // Detected from the user agent: the player asks the server about the file first.
  test.use({ userAgent: devices["iPhone 15"].userAgent });

  test("the previous video stops while the next one is being prepared", async ({
    page,
  }) => {
    const harbor = await idOf(page, "Harbor Lights");
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    let asked = 0;
    await page.route(/\/api\/videos\/\d+\/compat\/safari$/, async (route) => {
      if (route.request().url().includes(`/videos/${harbor}/`)) {
        asked += 1;
        await gate;
      }
      await route.fulfill({
        json: {
          kind: "safari",
          status: "ready",
          stage: null,
          progress: 100,
          error: null,
        },
      });
    });
    const video = await playInMiniPlayer(page, "Aurora Drift");
    // Every file the player is given from here on.
    await video.evaluate((v: HTMLVideoElement) => {
      const loads: string[] = [];
      (window as unknown as { loads: string[] }).loads = loads;
      v.addEventListener("loadstart", () => loads.push(v.currentSrc));
    });
    const saved = savedPositions(page, harbor);

    await videoCard(page, "Harbor Lights").first().click();
    await expect.poll(() => asked).toBeGreaterThan(0);
    await page.waitForTimeout(500);
    // The player is empty meanwhile: neither the old video under the new
    // one's title, nor a first try at the new one that is thrown away.
    await sendUnsavedPosition(page);
    expect
      .soft(
        await video.evaluate((v: HTMLVideoElement) => v.readyState),
        "media still loaded"
      )
      .toBe(0);
    expect(saved, "places saved in the next video").toEqual([]);

    release();
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(0.2);
    const loads = await page.evaluate(
      () => (window as unknown as { loads: string[] }).loads
    );
    expect(loads).toHaveLength(1);
    expect(loads[0]).toContain(`/api/videos/${harbor}/stream`);
    expect(asked, "times the server was asked").toBe(1);
  });
});

test.describe("on iOS 27", () => {
  // The subtitles are answered here; the worker would ask the server instead.
  test.use({ serviceWorkers: "block" });

  // iOS 27 refuses a file, whatever its codec, when the <video> already holds an
  // English <track> as it starts to load (#264; video.js #9648). A track added
  // once the metadata is there is fine.
  test("a video with English subtitles plays where iOS refuses early tracks", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const refused = new WeakSet<EventTarget>();
      const on = (type: string, fn: (e: Event) => void) =>
        window.addEventListener(type, fn, true);
      on("loadstart", (e) => {
        const v = e.target as HTMLVideoElement;
        refused.delete(v);
        delete (v as unknown as { error?: unknown }).error;
        if (!v.querySelector("track[srclang^='en']")) return;
        refused.add(v);
        Object.defineProperty(v, "error", {
          value: { code: 4, message: "" },
          configurable: true,
        });
        v.pause();
        v.dispatchEvent(new Event("error"));
      });
      for (const type of ["loadedmetadata", "canplay", "playing", "timeupdate"])
        on(type, (e) => {
          if (refused.has(e.target!)) e.stopImmediatePropagation();
        });
    });
    await page.route(/\/api\/videos\/\d+$/, async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const response = await route.fetch();
      const json = await response.json();
      json.subtitles = [{ lang: "en", auto: false }];
      return route.fulfill({ response, json });
    });
    await page.route(/\/api\/videos\/\d+\/subtitles\/en/, (route) =>
      route.fulfill({
        contentType: "text/vtt",
        body: "WEBVTT\n\n00:00:00.000 --> 00:00:19.000\nHello\n",
      })
    );
    const video = page.locator("video:not([data-horde='card-preview'])");
    const playedPast = (sec: number) =>
      expect
        .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentTime))
        .toBeGreaterThan(sec);
    const cues = () =>
      video.evaluate(
        (v: HTMLVideoElement) => v.textTracks[0]?.cues?.length ?? 0
      );

    await page.goto(`/watch/${await idOf(page, "Aurora Drift")}`);
    await playedPast(1.2);
    // The tracks still come, for picture in picture and iOS's own fullscreen.
    await expect.poll(cues).toBe(1);

    // A hiccup loads the same file again, without them.
    await video.evaluate((v) => v.dispatchEvent(new Event("error")));
    await expect.poll(cues).toBe(0);
    await playedPast(1.2);
    await expect.poll(cues).toBe(1);

    // And so does the next video, in the same element.
    await openNav(page, "Home");
    await videoCard(page, "Harbor Lights").first().click();
    await expect(page).toHaveURL(/\/watch\/\d+$/);
    await expect
      .poll(() => video.evaluate((v: HTMLVideoElement) => v.currentSrc))
      .toContain(`/api/videos/${await idOf(page, "Harbor Lights")}/`);
    await playedPast(0.5);
    await expect(
      page.getByText(/could not be played|couldn.t play/)
    ).toHaveCount(0);
  });
});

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
