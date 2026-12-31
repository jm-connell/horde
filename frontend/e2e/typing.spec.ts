import type { Locator, Page } from "@playwright/test";
import {
  CSRF_HEADERS,
  expect,
  openNav,
  openSearchBox,
  test,
  videoCard,
} from "./fixtures";

/**
 * Typing in a search box must stay instant however much the page lists, and
 * what follows from it (narrowing a list, asking the server) waits for a pause.
 * So must going back to a long list.
 */

/** Longer than any block with a processor slowed down four times. Drawing the
 *  list again at each letter blocked the page for five seconds and more. */
const LONGEST_BLOCK_MS = 1500;
const CPU_SLOWDOWN = 4;
const CHANNELS = 1000;
const VIDEOS = 600;

const WORDS = ["Pottery", "Trail", "Glaze", "Signal", "Garden", "Copper"];
const channelName = (i: number) => `${WORDS[i % WORDS.length]} Channel ${i}`;
const channelUrl = (i: number) => `https://youtube.com/@channel${i}`;

/** Many channels, all subscribed to, Ask on for each, and a YouTube that finds nothing. */
async function manyChannels(page: Page) {
  const each = <T>(make: (i: number) => T) =>
    Array.from({ length: CHANNELS }, (_, i) => make(i));
  const answers: Record<string, unknown> = {
    "/api/channels/subscriptions": {
      items: each((i) => ({
        channel_url: channelUrl(i),
        channel_name: channelName(i),
        following: true,
        autodownload: false,
        quality_preset: null,
        retention: null,
        video_count: 0,
        subscriber_count: 1000 + i,
        checked_at: null,
      })),
      next_cursor: null,
    },
    "/api/ask/channels": {
      items: each((i) => ({
        id: i + 1,
        channel_url: channelUrl(i),
        channel_name: channelName(i),
        status: "ready",
        include_streams: false,
        limit: 500,
        videos: 0,
        fetched: 0,
        pending: 0,
        no_captions: 0,
        unavailable: 0,
        passages: 0,
        created_at: "2026-12-01T10:00:00Z",
      })),
      next_cursor: null,
      available: true,
      reading: true,
    },
    "/api/channels": each((i) => ({
      channel: channelName(i),
      channel_url: channelUrl(i),
      count: 1,
      last_download_at: "2026-12-01T10:00:00Z",
      subscriber_count: null,
      retention: null,
    })),
    "/api/channels/avatar": { url: null },
    "/api/channels/search": { results: [] },
  };
  await page.route(
    (url) => url.pathname in answers,
    (route) =>
      route.fulfill({ json: answers[new URL(route.request().url()).pathname] })
  );
}

const subscriptionsBox = (page: Page) =>
  page.getByLabel("Find a YouTube channel: name, link or @handle");
const subscriptionCards = (page: Page) =>
  page.locator("ul[aria-label='Subscriptions'] > li");

/**
 * Type like a person, who does not wait for the page: a key every 80 ms,
 * whether or not the letter before has been handled. Returns the longest time
 * the page was blocked from the first key until `done`.
 */
async function longestBlockTyping(
  page: Page,
  box: Locator,
  text: string,
  done: () => Promise<void>
): Promise<number> {
  await box.click();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: CPU_SLOWDOWN });
  await page.evaluate(() => {
    const blocks: number[] = [];
    Object.assign(window, { blocks });
    new PerformanceObserver((list) =>
      list.getEntries().forEach((entry) => blocks.push(entry.duration))
    ).observe({ type: "longtask" });
  });
  const keys: Promise<unknown>[] = [];
  for (const key of text) {
    keys.push(
      cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key, text: key }),
      cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key })
    );
    await new Promise((resolve) => setTimeout(resolve, 80));
  }
  await Promise.all(keys);
  await expect(box).toHaveValue(text);
  await done();
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 1 });
  return page.evaluate(() =>
    Math.max(0, ...(window as unknown as { blocks: number[] }).blocks)
  );
}

test("typing over a thousand subscriptions loses no letter and is never held up", async ({
  page,
}) => {
  await manyChannels(page);
  await page.goto("/subscriptions");
  await expect(subscriptionCards(page)).toHaveCount(CHANNELS);
  const block = await longestBlockTyping(
    page,
    subscriptionsBox(page),
    "glaze channel 44",
    // 44, 440 and 446: the others with these digits are not called Glaze.
    () => expect(subscriptionCards(page)).toHaveCount(3)
  );
  expect(block).toBeLessThan(LONGEST_BLOCK_MS);
});

/** Press a key every 100 ms of the page's clock, which stands still else. */
async function typeWithoutPause(page: Page, box: Locator, text: string) {
  await page.clock.pauseAt(Date.now() + 60_000);
  await box.click();
  for (const key of text) {
    await box.press(key);
    await page.clock.runFor(100);
  }
}

test("subscriptions narrow and YouTube is asked once typing pauses, not at each letter", async ({
  page,
}) => {
  const asked: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === "/api/channels/search")
      asked.push(url.searchParams.get("q") ?? "");
  });
  await page.clock.install();
  await manyChannels(page);
  await page.goto("/subscriptions");
  await expect(subscriptionCards(page)).toHaveCount(CHANNELS);
  const box = subscriptionsBox(page);
  const said = page.getByRole("status").filter({ hasText: "matching" });

  await typeWithoutPause(page, box, "channel99");
  await expect(subscriptionCards(page)).toHaveCount(CHANNELS);
  await expect(said).toHaveCount(0);
  expect(asked).toEqual([]);
  await page.clock.runFor(1000);
  // @channel99 and @channel990 to 999.
  await expect(subscriptionCards(page)).toHaveCount(11);
  await expect(said).toHaveText(/^Showing 11 channels .*“channel99”$/);
  await expect.poll(() => asked).toEqual(["channel99"]);

  // Emptying the box does not wait (the clock stands still), and the list of
  // the words before does not come back with the next letter.
  await box.fill("");
  await expect(subscriptionCards(page)).toHaveCount(CHANNELS);
  await box.press("c");
  await page.clock.runFor(100);
  await expect(subscriptionCards(page)).toHaveCount(CHANNELS);
  await expect(box).toBeFocused();
});

test("typing in the search bar is not held up by a large library", async ({
  page,
}) => {
  await page.clock.install();
  await manyChannels(page);
  const added = await page.request.post(
    `/api/e2e/bulk-videos?count=${VIDEOS}`,
    { headers: CSRF_HEADERS }
  );
  expect(added.ok()).toBeTruthy();
  await page.goto("/");
  const cards = page.locator("[data-horde='video-card']", {
    hasText: "Bulk video",
  });
  await expect(cards).toHaveCount(VIDEOS);
  // The page's clock stands still, so this is the letters alone.
  await page.clock.pauseAt(Date.now() + 60_000);
  const box = await openSearchBox(page);
  const block = await longestBlockTyping(page, box, "kiln fire", async () => {
    await expect(cards).toHaveCount(VIDEOS);
  });
  expect(block).toBeLessThan(LONGEST_BLOCK_MS);

  await page.clock.resume();
  await expect(page).toHaveURL(/q=kiln\+fire/);
  await expect(videoCard(page, "Kiln fire").first()).toBeVisible();
});

test("Home opens with a large library without laying the page out per card", async ({
  page,
}) => {
  const added = await page.request.post(
    `/api/e2e/bulk-videos?count=${VIDEOS}`,
    { headers: CSRF_HEADERS }
  );
  expect(added.ok()).toBeTruthy();
  const long = "with a title that always needs a second line on its card";
  await page.route(/\/api\/videos\?/, async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replace(
      /"(Bulk video \d+)"/g,
      `"$1 ${long}"`
    );
    await route.fulfill({ response, body });
  });
  await page.goto("/");
  const cards = page.locator("[data-horde='video-card']", {
    hasText: "Bulk video",
  });
  await expect(cards).toHaveCount(VIDEOS);
  await openNav(page, "Playlists");
  await expect(page.getByRole("heading", { name: "Playlists" })).toBeVisible();

  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Performance.enable");
  /** How often the browser has worked out styles and layout so far. */
  const work = async () => {
    const { metrics } = await cdp.send("Performance.getMetrics");
    const of = (name: string) => metrics.find((m) => m.name === name)!.value;
    return { styles: of("RecalcStyleCount"), layouts: of("LayoutCount") };
  };
  const before = await work();
  await openNav(page, "Home");
  await expect(cards).toHaveCount(VIDEOS);
  const after = await work();
  // About 50 of each, however many videos. A card that is measured alone, or
  // that applies the theme again, adds to them: it was two of each per card.
  expect(after.layouts - before.layouts).toBeLessThan(VIDEOS / 2);
  expect(after.styles - before.styles).toBeLessThan(VIDEOS / 2);

  // Cards that were off the screen are laid out once they are on it.
  await cards.last().scrollIntoViewIfNeeded();
  const title = cards.last().getByText(long);
  await expect
    .poll(async () => Math.round((await title.boundingBox())?.height ?? 0))
    .toBe(40);
});
