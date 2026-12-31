import type { Page } from "@playwright/test";
import { contextAs, expect, openSearchBox, test } from "./fixtures";

/** The seed's discovered videos (backend/app/e2e_seed.py E2E_DISCOVERED). */
const FOUND = "Night sky timelapse from a lighthouse";

/**
 * The browser suite keeps YouTube search off, which only changes the status
 * line; report it on (nothing here reaches YouTube: there is no gatherer offline).
 */
async function lookingOnYoutube(page: Page) {
  await page.route(/\/api\/discover\/status$/, async (route) => {
    let response;
    let status: Record<string, unknown>;
    try {
      response = await route.fetch();
      status = await response.json();
    } catch {
      return; // the page closed while a status read was in flight
    }
    await route.fulfill({ response, json: { ...status, enabled: true } });
  });
}

async function openRecommended(page: Page) {
  await lookingOnYoutube(page);
  await page.goto("/");
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  await expect(page.getByText(FOUND)).toBeVisible();
}

test("Recommended mixes the library with videos found on YouTube", async ({
  page,
}) => {
  await openRecommended(page);
  // Found videos come from channels the admin never watched.
  const card = page.locator(`[data-rec-key="discover001"]`);
  // Why it is there: on hover, not as a line under every card.
  await expect(card).toHaveAttribute("title", "New channel for you");
  // Library videos are in the same feed.
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
  // Library and found cards in one row are one height.
  const boxes = await page.locator("[data-rec-key]").evaluateAll((els) =>
    els.map((el) => {
      const r = el.getBoundingClientRect();
      return { top: Math.round(r.top), height: Math.round(r.height) };
    })
  );
  const firstRow = boxes.filter((b) => b.top === boxes[0].top);
  expect(firstRow.length).toBeGreaterThan(1);
  expect(new Set(firstRow.map((b) => b.height)).size).toBe(1);
  // The tab is remembered.
  await page.reload();
  await expect(page.getByText(FOUND)).toBeVisible();
});

test("source marks are off until Color-code Recommended is turned on", async ({
  page,
}) => {
  await openRecommended(page);
  const legend = page.getByRole("list", { name: "What the outlines mean" });
  const outlines = page.locator('[data-horde="source-outline"]');
  // Off by default: plain cards and no key (the source stays in the card's
  // text for screen readers).
  const found = page.locator(`[data-rec-key="discover001"]`);
  await expect(found.getByText("New to you.")).toBeAttached();
  await expect(legend).toHaveCount(0);
  await expect(outlines).toHaveCount(0);

  await page.goto("/settings?tab=library");
  await page
    .locator('[data-setting="recommended-sources"]')
    .getByRole("switch")
    .click();
  await openRecommended(page);
  await expect(legend).toBeVisible();
  // Downloaded cards carry the solid outline.
  await expect(
    page.locator('[data-horde="source-outline"].border-accent').first()
  ).toBeAttached();
  // The key belongs to Recommended, not the library.
  await page.getByRole("tab", { name: "Library", exact: true }).click();
  await expect(legend).toHaveCount(0);
});

test("there is one Recommended tab, and an old Recommended+ choice lands on it", async ({
  page,
}) => {
  await lookingOnYoutube(page);
  await page.addInitScript(() =>
    localStorage.setItem("horde.home.tab", "discover")
  );
  await page.goto("/");
  await expect(page.getByText(FOUND)).toBeVisible();
  await expect(
    page.getByRole("tab", { name: "Recommended", exact: true })
  ).toHaveAttribute("data-liquid-active", "true");
  await expect(page.getByRole("button", { name: "Recommended+" })).toHaveCount(
    0
  );
});

test("the home tab is remembered between visits, and a search does not change it", async ({
  page,
}) => {
  await lookingOnYoutube(page);
  await page.goto("/");
  const recommended = page.getByRole("tab", {
    name: "Recommended",
    exact: true,
  });
  await recommended.click();
  await expect(page.getByText(FOUND)).toBeVisible();
  await page.reload();
  await expect(recommended).toHaveAttribute("data-liquid-active", "true");
  await expect(page.getByText(FOUND)).toBeVisible();

  // A search lists library results; clearing it goes back to Recommended.
  const box = await openSearchBox(page);
  await box.fill("Harbor");
  await expect(page.getByRole("region", { name: /^Results/ })).toBeVisible();
  await box.fill("");
  await expect(page.getByText(FOUND)).toBeVisible();
  await expect(recommended).toHaveAttribute("data-liquid-active", "true");
  await page.reload();
  await expect(recommended).toHaveAttribute("data-liquid-active", "true");

  // Picking a tab during a search leaves the search for that tab.
  await box.fill("Harbor");
  await expect(page.getByRole("region", { name: /^Results/ })).toBeVisible();
  await recommended.click();
  await expect(box).toHaveValue("");
  await expect(page.getByText(FOUND)).toBeVisible();

  // Library is remembered the same way.
  await page.getByRole("tab", { name: "Library", exact: true }).click();
  await page.reload();
  await expect(
    page.getByRole("tab", { name: "Library", exact: true })
  ).toHaveAttribute("data-liquid-active", "true");
});

test("the home tab follows the account to another browser", async ({
  page,
  browser,
  baseURL,
}) => {
  await lookingOnYoutube(page);
  await page.goto("/");
  const saved = page.waitForResponse(
    (r) =>
      r.url().includes("/api/settings") &&
      r.request().method() === "PATCH" &&
      r.ok()
  );
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  await saved;

  const other = await contextAs(browser, baseURL, "admin");
  try {
    const elsewhere = await other.newPage();
    await elsewhere.goto("/");
    await expect(
      elsewhere.getByRole("tab", { name: "Recommended", exact: true })
    ).toHaveAttribute("data-liquid-active", "true");
  } finally {
    await other.close();
  }
});

test("the card menu and + Queue do not cover each other", async ({ page }) => {
  await openRecommended(page);
  const card = page.locator(`[data-rec-key="discover001"]`);
  await card.hover();
  const menu = card.getByRole("button", { name: "Tune recommendations" });
  const queue = card.getByRole("button", { name: "+ Queue" });
  await expect(menu).toBeVisible();
  await expect(queue).toBeVisible();
  const a = await menu.boundingBox();
  const b = await queue.boundingBox();
  if (!a || !b) throw new Error("both controls should be laid out");
  const apart =
    a.x + a.width <= b.x ||
    b.x + b.width <= a.x ||
    a.y + a.height <= b.y ||
    b.y + b.height <= a.y;
  expect(apart).toBe(true);
});

test("not interested removes a video, and undo brings it back", async ({
  page,
}) => {
  await openRecommended(page);
  const card = page.locator(`[data-rec-key="discover001"]`);
  await card.hover();
  await card.getByRole("button", { name: "Tune recommendations" }).click();
  await page.getByRole("menuitem", { name: "Not interested" }).click();
  await expect(card).toHaveCount(0);
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(card).toBeVisible();

  // Saved for good: gone after a reload.
  await card.hover();
  await card.getByRole("button", { name: "Tune recommendations" }).click();
  await page.getByRole("menuitem", { name: "Not interested" }).click();
  await expect(card).toHaveCount(0);
  await page.reload();
  await expect(page.getByText("Tracking the aurora by hand")).toBeVisible();
  await expect(page.locator(`[data-rec-key="discover001"]`)).toHaveCount(0);
});

test("blocking a channel removes all of its videos", async ({ page }) => {
  await openRecommended(page);
  const card = page.locator(`[data-rec-key="discover003"]`);
  await card.hover();
  await card.getByRole("button", { name: "Tune recommendations" }).click();
  await page
    .getByRole("menuitem", { name: "Don't recommend Tidepool Notes" })
    .click();
  await expect(page.getByText("Rock pools at low tide")).toHaveCount(0);
  await expect(page.getByText("What lives under a harbor pier")).toHaveCount(0);
  await page.reload();
  await expect(page.getByText(FOUND)).toBeVisible();
  await expect(page.getByText("Rock pools at low tide")).toHaveCount(0);

  // Account settings list it, and can take it back.
  await page.goto("/account");
  const hidden = page.getByRole("region", {
    name: "Hidden from recommendations",
  });
  await hidden
    .getByRole("button", { name: "Show Tidepool Notes again" })
    .click();
  await expect(hidden.getByText("Nothing hidden.")).toBeVisible();
  await openRecommended(page);
  await expect(page.getByText("Rock pools at low tide")).toBeVisible();
});

test("suggested channels can be subscribed to or dismissed", async ({
  page,
}) => {
  await openRecommended(page);
  const shelf = page.getByRole("region", { name: "Channels you might like" });
  await expect(shelf.getByText("Northern Skies")).toBeVisible();
  await expect(shelf.getByText("Tidepool Notes")).toBeVisible();
  // A tag or two on what each channel is about (here, the search that found it).
  await expect(
    shelf.getByRole("list", { name: "What Tidepool Notes is about" })
  ).toHaveText("rock pools");
  // It follows whole rows of cards: none of the rows above it is cut short.
  const above = await page.evaluate(() => {
    const grid = document.querySelector("[data-rec-key]")?.parentElement;
    const shelf = grid?.querySelector('[aria-label="Channels you might like"]');
    if (!grid || !shelf) return null;
    const columns =
      getComputedStyle(grid).gridTemplateColumns.split(" ").length;
    const before = [...grid.children].indexOf(shelf);
    const cards = grid.querySelectorAll("[data-rec-key]").length;
    return { columns, before, rows: Math.floor(cards / columns) };
  });
  expect(above).not.toBeNull();
  // Four rows, or as many as there are.
  expect(above!.before).toBe(above!.columns * Math.min(4, above!.rows));

  await shelf
    .getByRole("button", { name: "Don't suggest Tidepool Notes" })
    .click();
  await expect(shelf.getByText("Tidepool Notes")).toHaveCount(0);

  await shelf.getByRole("button", { name: "Subscribe" }).click();
  await expect(page.getByText("Subscribed to Northern Skies")).toBeVisible();
  const follows = await page.request.get("/api/follows");
  const urls = (
    (await follows.json()) as { items: { channel_url: string }[] }
  ).items.map((f) => f.channel_url);
  expect(urls).toContain("https://youtube.com/@northernskies");
});

test("suggested channels show the channel's picture", async ({ page }) => {
  const avatar = "https://yt3.googleusercontent.com/skies=s176-c-k-no-rj";
  await page.route(/\/api\/channels\/avatar\?/, (route) => {
    const url = new URL(route.request().url()).searchParams.get("url");
    return route.fulfill({
      json: { url: url?.includes("northernskies") ? avatar : null },
    });
  });
  await page.route(avatar, (route) =>
    route.fulfill({
      contentType: "image/png",
      body: Buffer.from(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
        "base64"
      ),
    })
  );
  await openRecommended(page);
  const shelf = page.getByRole("region", { name: "Channels you might like" });
  await expect(shelf.locator(`img[src="${avatar}"]`)).toBeVisible();
  // A channel without one shows its first letter instead.
  await expect(shelf.getByText("T", { exact: true })).toBeVisible();
});

test("Recommended is loaded ahead and opens at once", async ({ page }) => {
  await lookingOnYoutube(page);
  await page.addInitScript(() =>
    localStorage.setItem("horde.home.tab", "library")
  );
  const prefetched = page.waitForResponse(
    (r) =>
      r.url().includes("/api/discover/feed") &&
      r.url().includes("prefetch=true") &&
      r.ok()
  );
  await page.goto("/");
  await prefetched;
  // Opening the tab asks again (so the visit counts), but does not wait for it.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    await held;
    await route.continue();
  });
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  await expect(page.getByText(FOUND)).toBeVisible({ timeout: 1500 });
  release();
});

test("coming back to Recommended later shows the last page while it loads", async ({
  page,
}) => {
  await page.clock.install();
  await page.addInitScript(() =>
    localStorage.setItem("horde.home.tab", "recommended")
  );
  await lookingOnYoutube(page);
  await page.goto("/");
  await expect(page.getByText(FOUND)).toBeVisible();
  // Away for a while (watching something), long past the query cache's time.
  // (An in-app navigation: a page load would start a new session.)
  await page.evaluate(() => {
    history.pushState({}, "", "/history");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(
    page.getByRole("heading", { name: "History", level: 1 })
  ).toBeVisible();
  await page.clock.fastForward("20:00");
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    await held;
    await route.continue();
  });
  await page.goBack();
  await expect(page.getByText(FOUND)).toBeVisible({ timeout: 1500 });
  release();
});

test("Recommended can be browsed by the user's categories", async ({
  page,
}) => {
  // The browser suite has no AI, so no interests to group: the server's
  // answers are given a category here. Its list is one close match, one
  // looser one, and one more that is found while the page waits at the end.
  const asked: (string | null)[] = [];
  type Item = { key: string; stream?: { title?: string } | null };
  let all: Item[] = [];
  let waits = 0;
  const endAsks: number[] = [];
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    const url = new URL(route.request().url());
    const category = url.searchParams.get("category");
    const cursor = url.searchParams.get("cursor");
    asked.push(category);
    if (category && cursor) {
      // At the end: nothing yet the first time, then what was found.
      waits += 1;
      endAsks.push(Date.now());
      const found = all[0];
      await route.fulfill({
        json:
          waits < 3
            ? { items: [], next_cursor: "end", more: "loading", status }
            : {
                items: found ? [{ ...found, key: "foundlater1" }] : [],
                next_cursor: null,
                more: "exhausted",
                status,
              },
      });
      return;
    }
    url.searchParams.delete("category");
    let response;
    let body: { items: Item[]; status: unknown };
    try {
      response = await route.fetch({ url: url.toString() });
      body = await response.json();
    } catch {
      return; // the page moved on while this answer was in flight
    }
    all = body.items;
    status = body.status;
    const close = body.items.filter((i) => i.key === "discover001");
    const loose = body.items.filter((i) => i.key !== "discover001").slice(0, 1);
    await route.fulfill({
      response,
      json: {
        ...body,
        categories: [{ id: 7, name: "Night sky" }],
        ...(category
          ? {
              items: [...close, ...loose],
              loose_from: 1,
              more: "loading",
              next_cursor: "end",
            }
          : {}),
      },
    });
  });
  let status: unknown = null;
  await page.route(/\/api\/discover\/channels\?.*category=7/, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            name: "Sky Channel",
            url: "https://www.youtube.com/@skychannel",
            reason: null,
            videos: [],
            indexed: false,
            tags: [],
          },
        ],
      },
    })
  );
  await openRecommended(page);
  // Algorithm and Refresh sit at the end of the chip row.
  const row = page.locator('[data-horde="rec-category-row"]');
  await expect(row.getByRole("button", { name: "Algorithm" })).toBeVisible();
  await expect(row.getByRole("button", { name: "Refresh" })).toBeVisible();
  const shelf = page.getByRole("region", { name: "Channels you might like" });
  await expect(shelf).toBeVisible();

  await row.getByRole("button", { name: "Night sky", exact: true }).click();
  await expect(page.getByText(FOUND)).toBeVisible();
  expect(asked).toContain("7");
  // The looser match comes after the divider.
  const divider = page.locator('[data-horde="rec-further-afield"]');
  await expect(divider).toHaveText(/Further afield/);
  // Scrolled to the end: more was looked for, arrived, and then there was
  // no more.
  await page.locator("[data-rec-key]").last().scrollIntoViewIfNeeded();
  await page.mouse.wheel(0, 2000);
  await expect(page.locator('[data-rec-key="foundlater1"]')).toBeVisible({
    timeout: 15_000,
  });
  await expect(page.locator("[data-rec-key]")).toHaveCount(3);
  // While nothing had arrived it asked again after a pause, not in a burst.
  expect(endAsks.length).toBe(3);
  expect(endAsks[1] - endAsks[0]).toBeGreaterThan(2000);
  expect(endAsks[2] - endAsks[1]).toBeGreaterThan(2000);
  await expect(page.locator('[data-horde="rec-category-end"]')).toBeVisible();
  // The category has its own channels to suggest.
  await expect(shelf.getByText("Sky Channel")).toBeVisible();

  await row.getByRole("button", { name: "For you", exact: true }).click();
  await expect(divider).toHaveCount(0);
  await expect(shelf.getByText("Sky Channel")).toHaveCount(0);
});

test("Refresh shows that new picks are loading until they arrive", async ({
  page,
}) => {
  // A phone, where the feed runs well past one screen.
  await page.setViewportSize({ width: 412, height: 839 });
  await openRecommended(page);
  // Hold the reshuffled page (it carries a seed) until the test lets it go.
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/discover\/feed\?.*seed=/, async (route) => {
    await held;
    try {
      await route.continue();
    } catch {
      // the page closed while the answer was held
    }
  });
  const refresh = page.getByRole("button", { name: "Refresh" });
  await refresh.click();
  const loading = page.getByRole("status").filter({
    hasText: "Loading new picks",
  });
  await expect(loading).toBeVisible();
  await expect(refresh).toHaveAttribute("aria-busy", "true");
  // The old picks stay on screen meanwhile.
  await expect(page.getByText(FOUND)).toBeVisible();

  // Scrolled down the dimmed cards, the note is still in sight.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await expect(loading).toBeInViewport();

  release();
  await expect(loading).toHaveCount(0);
  await expect(refresh).not.toHaveAttribute("aria-busy", "true");
});

test("a thumbnail that fails to load leaves the card's plain placeholder", async ({
  page,
}) => {
  await page.route(/i\.ytimg\.com|\/vi\//, (route) => route.abort());
  await openRecommended(page);
  const card = page.locator('[data-rec-key="discover001"]');
  await expect(card.locator("svg").first()).toBeVisible();
  await expect(card.locator("img.ui-fade-img")).toHaveCount(0);
  // Same on the channel suggestions' small thumbnails.
  const shelf = page.getByRole("region", { name: "Channels you might like" });
  await expect(shelf.locator("img.ui-fade-img")).toHaveCount(0);
});

test("a thumbnail that fails falls back to YouTube's standard one", async ({
  page,
}) => {
  // What the card asks for first is missing: for one video the request
  // fails, for the other YouTube answers with its grey 120x90 "no thumbnail"
  // picture (which loads, so no error is raised). The standard size works.
  const svg = (w: number, h: number) =>
    `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" fill="#888"/></svg>`;
  const asked: string[] = [];
  await page.route(/i\.ytimg\.com\/vi\/[^/]+\//, (route) => {
    const url = route.request().url();
    asked.push(url);
    if (url.includes("/mqdefault.jpg"))
      return route.fulfill({
        contentType: "image/svg+xml",
        body: svg(320, 180),
      });
    if (url.includes("discover001")) return route.abort();
    return route.fulfill({ contentType: "image/svg+xml", body: svg(120, 90) });
  });
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    const found = body.items.find(
      (i: { key: string }) => i.key === "discover001"
    );
    await route.fulfill({
      response,
      json: {
        ...body,
        items: [
          found,
          {
            ...found,
            key: "greyplace01",
            stream: {
              ...found.stream,
              id: "greyplace01",
              title: "Another night sky",
              thumbnail_url: "https://i.ytimg.com/vi/greyplace01/hq720.jpg",
            },
          },
        ],
      },
    });
  });
  await openRecommended(page);
  for (const key of ["discover001", "greyplace01"]) {
    const img = page.locator(`[data-rec-key="${key}"] img.ui-fade-img`);
    await expect(img).toHaveAttribute(
      "src",
      `https://i.ytimg.com/vi/${key}/mqdefault.jpg`
    );
    await expect(img).toHaveAttribute("data-loaded", "true");
  }
  expect(asked.some((u) => u.includes("greyplace01/hq720.jpg"))).toBe(true);
});
