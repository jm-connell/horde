import { devices, type Page } from "@playwright/test";
import {
  expect,
  openDownload,
  settled,
  streamQueueEvents,
  test,
  videoCard,
} from "./fixtures";

const STREAM = "https://www.youtube.com/watch?v=dlpanel0001";
const OTHER = "https://www.youtube.com/watch?v=dlpanel0002";
const watchPath = (url: string) => `/watch?url=${encodeURIComponent(url)}`;
const TITLE = "Rebuilding a whole homelab in one weekend, from the rack up";

/** A streamed video whose media never loads (no yt-dlp here), sizes known. */
async function openStream(
  page: Page,
  channel = "Northwind",
  channel_url: string | null = null,
  {
    available_presets = ["1080p", "720p", "480p", "audio"],
    preview_height = 1080,
  } = {}
) {
  await page.route(/\/api\/preview\/meta\?/, (route) => {
    const other = decodeURIComponent(route.request().url()).includes(OTHER);
    return route.fulfill({
      json: {
        id: other ? "dlpanel0002" : "dlpanel0001",
        title: other ? "Another stream" : TITLE,
        channel,
        channel_url,
        description: "",
        duration: 600,
        thumbnail_url: null,
        source_url: other ? OTHER : STREAM,
        library_video_id: null,
        subtitles: [],
        available_presets,
        preview_height,
        view_count: 1200,
        published_at: "2024-05-01T00:00:00Z",
      },
    });
  });
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(/\/api\/downloads\/preview/, (route) =>
    route.fulfill({
      json: {
        is_playlist: false,
        title: TITLE,
        channel: "Northwind",
        channel_url: null,
        thumbnail_url: null,
        entry_count: null,
        available_presets,
        preset_sizes: { "1080p": 250e6, "720p": 136e6, "480p": 73e6 },
      },
    })
  );
  await page.goto(watchPath(STREAM));
  await expect(
    page.getByRole("heading", { name: TITLE, level: 1 })
  ).toBeVisible();
}

const button = (page: Page) => page.locator("[data-horde='download-button']");
const panelOf = (page: Page) => page.getByRole("dialog", { name: "Download" });

test("a stream downloads to the library from the panel, and the button shows how far it is", async ({
  page,
}) => {
  const [seeded] = await (await page.request.get("/api/downloads")).json();
  const job = {
    ...seeded,
    id: 90001,
    url: STREAM,
    title: TITLE,
    status: "downloading",
    destination: "library",
    replace_video_id: null,
    progress: 0,
  };
  let sent: Record<string, unknown> | null = null;
  let cancelled = false;
  await page.route(/\/api\/downloads$/, (route) => {
    if (route.request().method() !== "POST")
      return route.fulfill({ json: sent && !cancelled ? [job] : [] });
    sent = route.request().postDataJSON();
    return route.fulfill({ json: job });
  });
  await page.route(/\/api\/downloads\/90001/, (route) => {
    cancelled = true;
    return route.fulfill({ json: { ...job, status: "cancelled" } });
  });
  await streamQueueEvents(page, () =>
    sent && !cancelled
      ? [{ job_id: job.id, status: "downloading", progress: 42 }]
      : []
  );
  await openStream(page);
  await expect(button(page)).toHaveAttribute("data-status", "none");

  await button(page).click();
  const panel = panelOf(page);
  await panel.locator("[data-place='library']").click();
  await panel.getByRole("button", { name: /^720p/ }).click();
  await panel.getByRole("button", { name: "Download · 130 MB" }).click();
  await expect(panel).toHaveCount(0);
  expect(sent).toMatchObject({ url: STREAM, quality_preset: "720p" });
  await expect(button(page)).toHaveAttribute("data-status", "active");
  await expect(button(page)).toHaveAccessibleName("Downloading 42%");

  // It is this stream's: the next one opened has a button of its own.
  const follow = (url: string) =>
    page.evaluate((to) => {
      history.pushState({}, "", to);
      dispatchEvent(new PopStateEvent("popstate"));
    }, watchPath(url));
  await follow(OTHER);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    "Another stream"
  );
  await expect(button(page)).toHaveAttribute("data-status", "none");
  await follow(STREAM);
  await expect(button(page)).toHaveAttribute("data-status", "active");

  // Under way there is nothing to choose, only to stop.
  await button(page).click();
  await expect(panel.getByText("Downloading 42%")).toBeVisible();
  await expect(panel.getByRole("button", { name: /^720p/ })).toHaveCount(0);
  await panel.getByRole("button", { name: "Cancel download" }).click();
  await expect(button(page)).toHaveAttribute("data-status", "none");
});

test("a small video is offered in its own size, not as 480p", async ({
  page,
}) => {
  // The lowest preset is 480p: what a 240p source gives under it is 240p.
  const available_presets = ["480p", "audio"];
  const chips = panelOf(page).getByRole("group", { name: "Quality" });

  await openStream(page, "Northwind", null, {
    available_presets,
    preview_height: 240,
  });
  await button(page).click();
  await expect(chips.getByRole("button")).toHaveText([/^240p/, /^Audio only/]);

  // A library video of that size, looked up at YouTube for other qualities.
  await page.route(/\/api\/videos\/\d+$/, async (route) => {
    const response = await route.fetch();
    const json = { ...(await response.json()), height_px: 240 };
    json.source_url = STREAM;
    await route.fulfill({ response, json });
  });
  await page.goto("/");
  await videoCard(page, "Kiln fire").first().click();
  await button(page).click();
  await panelOf(page).locator("[data-place='library']").click();
  await expect(chips.getByRole("button")).toHaveText([/^240p/, /^Audio only/]);
  await expect(chips.getByRole("button", { name: /^240p/ })).toHaveAttribute(
    "aria-pressed",
    "true"
  );
});

test("the panel offers a subscription to a YouTube channel, quietly", async ({
  page,
}) => {
  const line = panelOf(page).getByText("Not subscribed to Panel Pottery");
  await openStream(page, "Panel Pottery", "https://www.youtube.com/@panelpots");
  await button(page).click();
  await expect(line).toBeVisible();
  // Downloading needs no answer to it.
  await expect(
    panelOf(page).getByRole("button", { name: /^Download/ })
  ).toBeEnabled();
  await panelOf(page).getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByText("Subscribed to Panel Pottery")).toBeVisible();
  await expect(line).toBeHidden();

  // Turned down (or unsubscribed from): not offered again.
  await page.request.delete(
    `/api/follows?channel_url=${encodeURIComponent("https://www.youtube.com/@panelpots")}`,
    { headers: { "X-Horde-Request": "1" } }
  );
  await page.reload();
  await button(page).click();
  await expect(panelOf(page)).toBeVisible();
  await expect(line).toBeHidden();
});

test("the panel offers no subscription where there is none to have", async ({
  page,
}) => {
  await openStream(page, "Someone", "https://x.com/someone");
  await button(page).click();
  await expect(panelOf(page)).toBeVisible();
  await expect(panelOf(page).getByText("Not subscribed")).toHaveCount(0);
});

test("the panel grows out of its button and goes back into it", async ({
  page,
}) => {
  await openStream(page);
  const from = (await button(page).boundingBox())!;
  // Held from its first frame: a busy machine would be past it before a look.
  await page.evaluate(() => {
    const animate = Element.prototype.animate;
    Element.prototype.animate = function (...args) {
      const moving = animate.apply(this, args);
      if (this.querySelector("[data-horde='download-panel']")) moving.pause();
      return moving;
    };
  });
  /** The panel's box with its movement at `at` (0 to 1). */
  const heldAt = (at: number) =>
    panelOf(page).evaluate((panel, at) => {
      const moving = panel.parentElement!.getAnimations()[0]!;
      moving.currentTime = at * Number(moving.effect!.getTiming().duration);
      const { x, y, width, height } = panel.getBoundingClientRect();
      const { opacity } = getComputedStyle(panel.parentElement!);
      if (at === 1) moving.finish();
      return { x: x + width / 2, y, width, height, opacity };
    }, at);

  await button(page).click();
  const seed = await heldAt(0);
  expect(seed.width).toBeLessThan(30);
  expect(Math.abs(seed.x - (from.x + from.width / 2))).toBeLessThan(15);
  expect(Math.abs(seed.y - (from.y + from.height))).toBeLessThan(4);
  const full = await heldAt(1);
  expect(full.width).toBeGreaterThan(500);
  // One scale for both, so the text is never bent; and never see-through.
  const middle = seed.width / seed.height;
  expect(Math.abs(middle - full.width / full.height)).toBeLessThan(0.1);
  expect([seed.opacity, full.opacity]).toEqual(["1", "1"]);

  // The place cards and the quality buttons have the same corners.
  const corners = await panelOf(page)
    .locator("[data-place], [aria-label='Quality'] button")
    .evaluateAll((els) => els.map((el) => getComputedStyle(el).borderRadius));
  expect(new Set(corners).size).toBe(1);
  await expect(
    panelOf(page).getByRole("button", { name: /^Audio only/ })
  ).toBeVisible();

  await button(page).click();
  const back = await heldAt(1);
  expect(back.width).toBeLessThan(30);
  await expect(panelOf(page)).toHaveCount(0);
});

test("over plain http a video is saved as a file, and the panel says so", async ({
  page,
}) => {
  await page.addInitScript(() =>
    Object.defineProperty(window, "isSecureContext", { value: false })
  );
  await page.goto("/");
  await videoCard(page, "Kiln fire").first().click();
  await button(page).click();
  const panel = panelOf(page);
  await panel.locator("[data-place='device']").click();
  await expect(panel.locator("[data-place='device']")).toContainText(
    "Saves a video file"
  );
  const saving = page.waitForEvent("download");
  await panel.getByRole("button", { name: /^Download/ }).click();
  expect((await saving).suggestedFilename()).toMatch(/\.mp4$/);
});

test("the title has its own row, and the buttons share the next one with the details", async ({
  page,
}) => {
  await page.setViewportSize({ width: 900, height: 900 });
  await openStream(page);
  const box = async (selector: string) =>
    (await page.locator(selector).boundingBox())!;
  const title = await box("h1");
  const buttons = await box("[data-horde='watch-actions']");
  const player = await box("[data-watch-player]");
  expect(title.width).toBeGreaterThan(player.width - 2);
  expect(buttons.y).toBeGreaterThanOrEqual(title.y + title.height);
  const channel = (await page
    .getByRole("link", { name: "Northwind" })
    .first()
    .boundingBox())!;
  expect(channel.y).toBeGreaterThan(buttons.y);
  expect(channel.y + channel.height).toBeLessThan(buttons.y + buttons.height);

  // The window opens down from the button, clear of the video.
  await button(page).click();
  const panel = (await panelOf(page).boundingBox())!;
  expect(panel.y).toBeGreaterThanOrEqual(buttons.y + buttons.height);

  // Long details push the buttons to a row of their own, still at the right,
  // where the window has the room to open.
  await page.unrouteAll();
  await openStream(
    page,
    "The Northwind Company of Homelab Builders and Friends"
  );
  const below = await box("[data-horde='watch-actions']");
  expect(below.y).toBeGreaterThan(
    (await page.getByText("1.2K views").boundingBox())!.y + 10
  );
  await button(page).click();
  expect((await panelOf(page).boundingBox())!.x).toBeGreaterThanOrEqual(0);
});

test.describe("on a phone", () => {
  test.use({
    viewport: { width: 390, height: 844 },
    screen: { width: 390, height: 844 },
    userAgent: devices["Pixel 7"].userAgent,
    isMobile: true,
    hasTouch: true,
  });

  test("everything is in the ••• menu, and the panel leaves the video clear", async ({
    page,
  }) => {
    const firstItems = async () => {
      await page.getByTitle("More actions").click();
      const items = page.getByRole("menuitem");
      await expect(items.nth(2)).toBeVisible();
      const names = (await items.allTextContents()).slice(0, 3);
      await page.keyboard.press("Escape");
      await settled(page);
      return names;
    };
    await page.goto("/");
    await videoCard(page, "Kiln fire").first().click();
    const library = await firstItems();
    expect(library).toEqual(["Back", "Add to playlist…", "Download…"]);
    await openStream(page);
    expect(await firstItems()).toEqual(library);

    const panel = await openDownload(page);
    await expect(panel.locator("[data-place='device']")).toContainText(
      "This deviceOffline · In-app"
    );
    const player = (await page.locator("[data-watch-player]").boundingBox())!;
    const dim = (await page
      .locator("[data-horde='download-backdrop'] > div")
      .boundingBox())!;
    const bottomOfVideo = player.y + player.height;
    expect(dim.y).toBeGreaterThanOrEqual(bottomOfVideo - 1);
    await expect
      .poll(async () => (await panel.boundingBox())!.y)
      .toBeGreaterThan(bottomOfVideo);

    // A tap beside it closes it.
    await page.touchscreen.tap(20, bottomOfVideo + 20);
    await expect(panel).toHaveCount(0);

    // On its side the phone is low: all of the panel can still be reached.
    await page.setViewportSize({ width: 667, height: 340 });
    await openDownload(page);
    const start = panel.getByRole("button", { name: /^Download/ });
    await start.scrollIntoViewIfNeeded();
    await expect(start).toBeInViewport();
    expect((await panel.boundingBox())!.y).toBeGreaterThan(0);
  });

  test("the ••• ends the details line at every width and size", async ({
    page,
  }) => {
    for (const size of ["medium", "xl"]) {
      await page.addInitScript(
        (size) =>
          localStorage.setItem(
            "horde.settings",
            JSON.stringify({ fontSize: size, textSize: size })
          ),
        size
      );
      await openStream(
        page,
        "The Northwind Company of Homelab Builders and Friends"
      );
      for (const width of [320, 390, 768]) {
        await page.setViewportSize({ width, height: 844 });
        await expect(async () => {
          const dots = (await page
            .getByTitle("More actions")
            .locator("svg")
            .boundingBox())!;
          const views = (await page.getByText("1.2K views").boundingBox())!;
          const title = (await page.locator("h1").boundingBox())!;
          const middle = (box: typeof dots) => box.y + box.height / 2;
          expect(Math.abs(middle(dots) - middle(views))).toBeLessThan(2);
          expect(
            Math.abs(dots.x + dots.width - (title.x + title.width))
          ).toBeLessThan(2);
        }).toPass({ timeout: 5000 });
      }
      await page.unrouteAll();
    }
  });

  test("all of the ••• menu can be reached on a low screen", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 640, height: 340 });
    await page.goto("/");
    await videoCard(page, "Kiln fire").first().click();
    const dots = page.getByTitle("More actions");
    await dots.evaluate((el) => el.scrollIntoView({ block: "center" }));
    await dots.click();
    for (const name of ["Delete", "Back"]) {
      const item = page.getByRole("menuitem", { name });
      await item.scrollIntoViewIfNeeded();
      await expect(item).toBeInViewport({ ratio: 1 });
    }
  });

  test("a panel closed by a wider window stays closed", async ({ page }) => {
    await openStream(page);
    const panel = await openDownload(page);
    await page.setViewportSize({ width: 950, height: 844 });
    await expect(button(page)).toBeVisible();
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(button(page)).toHaveCount(0);
    await expect(panel).toHaveCount(0);
  });

  test("no quality is left alone on a row", async ({ page }) => {
    const all = ["2160p", "1440p", "1080p", "720p", "480p", "audio"];
    for (const [count, rows] of [
      [4, [4]],
      [5, [3, 2]],
      [6, [3, 3]],
    ] as const) {
      await openStream(page, "Northwind", null, {
        available_presets: all.slice(-count),
      });
      const panel = await openDownload(page);
      const tops = await panel
        .getByRole("group", { name: "Quality" })
        .getByRole("button")
        .evaluateAll((els) => els.map((el) => (el as HTMLElement).offsetTop));
      const lengths = [...new Set(tops)].map(
        (top) => tops.filter((t) => t === top).length
      );
      expect(lengths).toEqual(rows);
      await page.unrouteAll();
    }
  });
});

test("a library video offers no quality before it is known which there are", async ({
  page,
}) => {
  let answer = () => {};
  const answered = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/api\/videos\/\d+$/, async (route) => {
    const response = await route.fetch();
    const json = { ...(await response.json()), source_url: STREAM };
    await route.fulfill({ response, json });
  });
  await page.route(/\/api\/downloads\/preview/, async (route) => {
    await answered;
    await route.fulfill({
      json: {
        is_playlist: false,
        title: TITLE,
        channel: "Kiln",
        channel_url: null,
        thumbnail_url: null,
        entry_count: null,
        available_presets: ["1080p", "720p", "480p", "audio"],
        preset_sizes: {},
      },
    });
  });
  await page.goto("/");
  await videoCard(page, "Kiln fire").first().click();
  const panel = await openDownload(page);
  await panel.locator("[data-place='library']").click();
  const qualities = panel.getByRole("group", { name: "Quality" });
  await expect(
    panel.getByRole("status", { name: "Looking up qualities" })
  ).toBeVisible();
  await expect(qualities).toHaveCount(0);
  answer();
  await expect(qualities.getByRole("button")).toHaveCount(4);
});

test("the player keeps its place while a stream loads", async ({ page }) => {
  await openStream(page); // Its media never comes.
  const video = page.locator("video");
  await expect(video).toBeVisible();
  const box = (await video.boundingBox())!;
  expect(box.height).toBeGreaterThan(300);
  // The bar lines up with the picture in theater mode; none is known yet.
  const brand = page.locator("header").getByRole("link", { name: "HORDE" });
  expect((await brand.boundingBox())!.x).toBeLessThan(60);
});
