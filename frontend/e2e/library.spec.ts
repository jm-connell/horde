import {
  channelRow,
  CSRF_HEADERS,
  expect,
  feedCard,
  hasChannelRail,
  openChannel,
  openSearchBox,
  test,
  videoCard,
} from "./fixtures";

test("home shows the library, continue watching, tag pages, and search", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Continue watching" })
  ).toBeVisible();
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  // Posted (May 14, 2024) as relative time, with the date as its tooltip.
  await expect(videoCard(page, "Aurora Drift").first()).toContainText(
    /\b\d+y ago/
  );
  await expect(
    videoCard(page, "Aurora Drift").first().locator('[title="May 14, 2024"]')
  ).toHaveText(/^\d+y ago$/);
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  if (hasChannelRail(page)) {
    await expect(page.getByRole("button", { name: /Northwind/ })).toBeVisible();
    await expect(channelRow(page, "Kiln")).toBeVisible();
  }

  // No tags button on home (Recommended has categories); a video's tag links
  // open a tag page.
  await expect(page.getByRole("button", { name: "Tags" })).toHaveCount(0);
  await page.goto("/?tag=ambient");
  await expect(
    page.getByRole("heading", { name: "#ambient", level: 1 })
  ).toBeVisible();
  await expect(videoCard(page, "Aurora Drift")).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toHaveCount(0);

  if (hasChannelRail(page)) {
    await page.getByRole("button", { name: "All channels" }).click();
    await expect(
      page.getByRole("switch", { name: "Toggle YouTube search results" })
    ).toHaveAttribute("aria-checked", "false");
  }
  await (await openSearchBox(page)).fill("Harbor");
  const matches = page.getByRole("region", { name: /^Results/ });
  await expect(videoCard(matches, "Harbor Lights")).toBeVisible();
  await expect(videoCard(matches, "Aurora Drift")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /Rest of your library/ })
  ).toBeVisible();
});

test("a new search starts at the top of the page", async ({ page }) => {
  const { width } = page.viewportSize() ?? { width: 1280 };
  await page.setViewportSize({ width, height: 420 });
  await page.goto("/");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  // To the bottom, then back up a little: the way back brings back a nav that
  // hid on the way down (each scroll its own frame, so neither is merged).
  await page.evaluate(async () => {
    const frame = () => new Promise((r) => requestAnimationFrame(() => r(0)));
    window.scrollTo(0, document.body.scrollHeight);
    await frame();
    await frame();
    window.scrollBy(0, -40);
    await frame();
    await frame();
  });
  await expect
    .poll(() => page.evaluate(() => window.scrollY))
    .toBeGreaterThan(100);
  const box = page
    .getByPlaceholder("Search", { exact: true })
    .locator("visible=true");
  if (!(await box.count())) {
    await page.getByRole("button", { name: "Search", exact: true }).click();
  }
  await box.fill("Harbor");
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test("channel page filters the local feed and switches layout", async ({
  page,
}) => {
  await page.goto("/");
  await openChannel(page, "Northwind");
  await expect(
    page.getByRole("heading", { name: "Northwind", level: 1 })
  ).toBeVisible();
  await expect(page.getByText("Channel feed unavailable")).toHaveCount(0);
  await expect(feedCard(page, "Cedar Notes")).toBeVisible();
  await expect(page.getByPlaceholder("Search this channel")).toBeVisible();
  await expect(page.getByRole("button", { name: "Feed sort" })).toBeVisible();
  // On, the page shows the downloaded videos as well: not "only undownloaded".
  await expect(
    page.getByRole("switch", { name: "Include undownloaded" })
  ).toBeChecked();

  await page.getByTitle("List view").click();
  await page.getByPlaceholder("Search this channel").fill("Harbor");
  await expect(feedCard(page, "Harbor Lights")).toBeVisible();
  await expect(feedCard(page, "Cedar Notes")).toHaveCount(0);

  await page.getByTitle("Grid view").click();
  await page.getByRole("button", { name: "Feed sort" }).click();
  await page.getByRole("option", { name: "Popular" }).click();
  await expect(
    page.getByText("Popularity is based on loaded videos")
  ).toBeVisible();
});

test("select mode selects a card without opening it", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await videoCard(page, "Kiln fire").click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByText("1 selected")).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete" })).toBeVisible();
  await page
    .getByRole("button", { name: "Cancel", exact: true })
    .first()
    .click();
  await expect(page.getByText("1 selected")).toHaveCount(0);
  await videoCard(page, "Kiln fire").click();
  await expect(page).toHaveURL(/\/watch\//);
});

test("sort control changes the library order", async ({ page }) => {
  await page.goto("/");
  const grid = page.locator(".page-shell--animate");
  await page.getByRole("button", { name: "Sort library" }).click();
  await page.getByRole("option", { name: "Title" }).click();
  await expect(
    page.getByRole("button", { name: "Sort library" })
  ).toContainText("Title");
  // Titles start at A; the arrow turns them round.
  await expect(grid.locator("[data-horde='video-card']").first()).toContainText(
    "Aurora Drift"
  );
  await expect(grid.locator("[data-horde='video-card']").last()).toContainText(
    "Paper Kites"
  );
  await page.getByTitle("Toggle sort direction").click();
  // The first card is Continue watching's, so the last one tells.
  await expect(grid.locator("[data-horde='video-card']").last()).toContainText(
    "Aurora Drift"
  );
});

/** Every built-in theme's `data-theme` (the default theme sets none). */
const THEME_ATTRS = [
  "",
  "oled",
  "terminal",
  "nord",
  "light",
  "indigo",
  "cyber",
  "sunset",
  "forest",
  "slate",
  "earthy",
  "frozen",
  "mocha",
];

test("the sort select is as see-through as the buttons beside it", async ({
  page,
}) => {
  for (const [look, ui] of Object.entries({
    "see-through panels": { translucent_panel_strength: 0.5 },
    "opaque panels": { translucent_panel_strength: 0 },
    "tinted panels": {
      translucent_panel_strength: 0.5,
      translucent_panel_tint_enabled: true,
    },
    "liquid glass": {
      translucent_panel_strength: 0.5,
      translucent_panel_tint_enabled: false,
      liquid_glass: true,
    },
  })) {
    const saved = await page.request.patch("/api/settings", {
      headers: CSRF_HEADERS,
      data: { ui },
    });
    expect(saved.ok()).toBe(true);
    await page.goto("/");
    await expect(
      page.getByRole("button", { name: "Sort library" })
    ).toBeVisible();
    await page.addStyleTag({ content: "* { transition: none !important; }" });
    const surfaces = await page.evaluate((themes) => {
      const row = document.querySelector("[data-header-filters]")!;
      const root = document.documentElement;
      return themes.map((theme) => {
        if (theme) root.dataset.theme = theme;
        else delete root.dataset.theme;
        return Array.from(row.querySelectorAll("button"), (button) => {
          const css = getComputedStyle(button);
          return [css.backgroundColor, css.backdropFilter, css.borderColor];
        });
      });
    }, THEME_ATTRS);
    surfaces.forEach(([sort, ...others], i) => {
      expect(others.length).toBe(2);
      for (const other of others)
        expect(sort, `${THEME_ATTRS[i] || "default"}, ${look}`).toEqual(other);
    });
  }
});

test("the sort select fits its text and keeps its width for every sort", async ({
  page,
}) => {
  await page.goto("/");
  const row = page.locator("[data-header-filters]");
  const sort = page.getByRole("button", { name: "Sort library" });
  await expect(sort).toContainText("Recently added");
  const boxes = () =>
    row.getByRole("button").evaluateAll((all) =>
      all.map((el) => {
        const { x, width } = el.getBoundingClientRect();
        return [Math.round(x), Math.round(width)];
      })
    );
  // The space from the text to the arrow, and from the arrow to the edge.
  const gaps = () =>
    sort.evaluate((el) => {
      const text = document.createRange();
      text.selectNodeContents(el);
      const words = text.getClientRects()[0];
      const arrow = el.querySelector("svg")!.getBoundingClientRect();
      const box = el.getBoundingClientRect();
      return [arrow.left - words.right, box.right - arrow.right];
    });
  const before = await boxes();
  const [toArrow, toEdge] = await gaps();
  expect(toArrow).toBeLessThan(16);
  expect(toEdge).toBeLessThan(16);

  for (const name of ["Title", "File size", "Random", "Recently added"]) {
    await sort.click();
    await page.getByRole("option", { name, exact: true }).click();
    await expect(sort).toContainText(name);
    expect(await boxes()).toEqual(before);
    // The arrow stays at the edge, as in any select.
    expect((await gaps())[1]).toBeCloseTo(toEdge, 0);
  }
});

test("continue watching dismisses from the row", async ({ page }) => {
  await page.goto("/");
  const row = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Continue watching" }),
  });
  const item = row.locator("div.group", { hasText: "Aurora Drift" });
  await item.hover();
  await item
    .getByRole("button", { name: "Remove from continue watching" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Continue watching" })
  ).toHaveCount(0);
  await expect(videoCard(page, "Aurora Drift")).toBeVisible();
});

test("clearing Continue watching asks first and says what stays", async ({
  page,
}) => {
  await page.goto("/");
  const row = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Continue watching" }),
  });
  await row.getByRole("button", { name: "Clear all" }).click();
  const ask = page.getByRole("dialog", { name: "Clear Continue watching?" });
  await expect(ask).toContainText("Your history stays");
  await ask.getByRole("button", { name: "Keep them" }).click();
  await expect(row.getByText("Aurora Drift")).toBeVisible();

  await row.getByRole("button", { name: "Clear all" }).click();
  await ask.getByRole("button", { name: "Clear all" }).click();
  await expect(row).toHaveCount(0);
});

test("a library the server hands over in pages still shows every video", async ({
  page,
}) => {
  // Re-cut the real answer into one-video pages: the grid has to follow the cursors.
  const cursors: (string | null)[] = [];
  let lastPageServed = false;
  await page.route(/\/api\/videos\?/, async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("continue_watching")) return route.fallback();
    const cursor = url.searchParams.get("cursor");
    cursors.push(cursor);
    url.searchParams.delete("cursor");
    url.searchParams.set("limit", "500");
    const real = await route.fetch({ url: url.toString() });
    const all: unknown[] = (await real.json()).items;
    const at = cursor ? Number(cursor) : 0;
    const next = at + 1 < all.length ? String(at + 1) : null;
    await route.fulfill({
      response: real,
      json: { items: all.slice(at, at + 1), next_cursor: next },
    });
    if (next === null) lastPageServed = true;
  });
  await page.goto("/");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(videoCard(page, "Harbor Lights")).toBeVisible();
  // Let the walk reach the last page so no request is in flight at teardown.
  await expect.poll(() => lastPageServed).toBe(true);
  expect(cursors.length).toBeGreaterThan(2);
});

test("a default sort that arrives after the library mounted is applied", async ({
  page,
}) => {
  await page.goto("/");
  const sortButton = page.getByRole("button", { name: "Sort library" });
  await expect(sortButton).toContainText("Recently added");

  // The saved default lands after mount (settings hydrate on a fresh device,
  // or another tab saves one): same path as a storage event.
  await page.evaluate(() => {
    const key = "horde.settings";
    const current = JSON.parse(localStorage.getItem(key) ?? "{}");
    localStorage.setItem(
      key,
      JSON.stringify({ ...current, defaultLibrarySort: "title" })
    );
    window.dispatchEvent(new StorageEvent("storage", { key }));
  });
  await expect(sortButton).toContainText("Title");

  // A sort picked in this session is not overridden by the default.
  await sortButton.click();
  await page.getByRole("option", { name: "Duration" }).click();
  await expect(sortButton).toContainText("Duration");
  await page.evaluate(() => {
    const key = "horde.settings";
    const current = JSON.parse(localStorage.getItem(key) ?? "{}");
    localStorage.setItem(
      key,
      JSON.stringify({ ...current, defaultLibrarySort: "file_size" })
    );
    window.dispatchEvent(new StorageEvent("storage", { key }));
  });
  await expect(sortButton).toContainText("Duration");
});

test("a tag link opens the filtered library and its chip clears it", async ({
  page,
}) => {
  await page.goto("/?tag=ambient");
  await expect(
    page.getByRole("heading", { name: "#ambient", level: 1 })
  ).toBeVisible();
  await expect(videoCard(page, "Aurora Drift")).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toHaveCount(0);

  await page.getByRole("button", { name: "Clear tag #ambient" }).click();
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
});

test("a channel link opens that channel and drops the legacy tab parameter", async ({
  page,
}) => {
  await page.goto("/?channel=Kiln&tab=feed");
  await expect(
    page.getByRole("heading", { name: "Kiln", level: 1 })
  ).toBeVisible();
  await expect(feedCard(page, "Kiln fire")).toBeVisible();
  await expect(feedCard(page, "Aurora Drift")).toHaveCount(0);
  await expect(page).not.toHaveURL(/tab=feed/);
  await expect(page).toHaveURL(/channel=Kiln/);
});

test("a channel is renamed from its settings", async ({ page }) => {
  await page.goto("/?channel=Kiln");
  await page.getByRole("button", { name: "Channel settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  await sheet.getByLabel("Channel name").fill("Kiln Works");
  await sheet.getByRole("button", { name: "Rename" }).click();
  await expect(sheet).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Kiln Works", level: 1 })
  ).toBeVisible();
  await expect(feedCard(page, "Kiln fire")).toBeVisible();
});

test("shift-click selects a range of cards and delete removes them", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  // The grid's cards; the continue-watching row above it has its own.
  const cards = page.locator("[data-horde='video-card'].video-card--feed");
  await expect(cards.first()).toBeVisible();
  const titles = await cards.allTextContents();
  expect(titles.length).toBeGreaterThan(3);

  await cards.nth(0).click();
  await cards.nth(2).click({ modifiers: ["Shift"] });
  await expect(page.getByText("3 selected")).toBeVisible();
  // A plain click on a selected card unselects just that card.
  await cards.nth(1).click();
  await expect(page.getByText("2 selected")).toBeVisible();

  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Move 2 videos to trash?" })
    .getByRole("button", { name: "Move to trash", exact: true })
    .click();
  await expect(page.getByText("2 selected")).toHaveCount(0);
  await expect(cards).toHaveCount(titles.length - 2);
});

test("resyncing the selected videos says what came of it", async ({ page }) => {
  await page.goto("/");
  const select = page.getByRole("button", { name: "Select", exact: true });
  const resync = page.getByRole("button", { name: "Resync metadata" });
  await select.click();
  await videoCard(page, "Kiln fire").click();
  // The seeded videos came from files: there is nothing to sync them with.
  await resync.click();
  await expect(
    page.getByText("The selected video has no source link to sync from")
  ).toBeVisible();
  await expect(page.getByText("1 selected")).toBeVisible();

  // The server works in the background: the result is only known later.
  const status = {
    running: true,
    total: 3,
    done: 1,
    failed: 0,
    skipped: 0,
    fields: [],
  };
  let asked = 0;
  await page.route(/\/api\/videos\/refresh-metadata$/, (route) =>
    route.fulfill({
      json: { started: true, detail: "Syncing 3 video(s)", total: 3 },
    })
  );
  await page.route(/\/api\/videos\/refresh-metadata\/status$/, (route) => {
    asked += 1;
    return route.fulfill({
      json:
        asked < 2
          ? status
          : {
              ...status,
              running: false,
              failed: 1,
              skipped: 1,
              last_error: "Sign in to confirm you're not a bot",
              last_error_kind: "bot",
            },
    });
  });
  await resync.click();
  await expect(
    page.getByText("Syncing 3 videos in the background")
  ).toBeVisible();
  await expect(page.getByText("1 selected")).toHaveCount(0);
  await expect(
    page.getByText(
      "Synced 1 video. Could not sync 1 video: YouTube is refusing this server for now. Skipped 1 video without a source link"
    )
  ).toBeVisible();

  // One that runs already is not started again.
  await page.route(/\/api\/videos\/refresh-metadata$/, (route) =>
    route.fulfill({
      json: {
        started: false,
        detail: "Metadata sync already running",
        total: 3,
      },
    })
  );
  await select.click();
  await videoCard(page, "Kiln fire").click();
  await resync.click();
  await expect(page.getByText("Metadata sync already running")).toBeVisible();
});

test("an in-app change of the ?tag= link replaces the open tag", async ({
  page,
}) => {
  await page.goto("/?tag=ambient");
  await expect(
    page.getByRole("heading", { name: "#ambient", level: 1 })
  ).toBeVisible();

  // A client-side navigation to another tag link (no page load).
  await page.evaluate(() => {
    window.history.pushState({}, "", "/?tag=craft");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(
    page.getByRole("heading", { name: "#craft", level: 1 })
  ).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(videoCard(page, "Aurora Drift")).toHaveCount(0);

  // And back to the home page, which clears the tag.
  await page.evaluate(() => {
    window.history.pushState({}, "", "/");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
});

test("the Recommended tab has no sort control", async ({ page }) => {
  // Recommended needs a ready AI backend; report one.
  await page.route(/\/api\/ai\/status$/, async (route) => {
    let response;
    let status: Record<string, unknown>;
    try {
      response = await route.fetch();
      status = await response.json();
    } catch {
      return; // the page closed while a status poll was in flight
    }
    await route.fulfill({
      response,
      json: { ...status, enabled: true, ready: true, paused: false },
    });
  });
  await page.goto("/");
  const sort = page.getByRole("button", { name: "Sort library" });
  await expect(sort).toBeVisible();

  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  await expect(sort).toHaveCount(0);
  await expect(
    page.locator('button[title="Toggle sort direction"]')
  ).toHaveCount(0);

  await page.getByRole("tab", { name: "Library", exact: true }).click();
  await expect(sort).toBeVisible();
});

test("the Recommended actions end the category row", async ({ page }) => {
  await page.goto("/");
  const tabs = page.getByRole("tablist", { name: "Home" });
  const recommended = tabs.getByRole("tab", { name: "Recommended" });
  await recommended.click();
  await expect(recommended).toHaveAttribute("aria-selected", "true");
  await expect(tabs.getByRole("tab", { name: "Library" })).toHaveAttribute(
    "aria-selected",
    "false"
  );

  // One row on every width, below the tabs: "For you" (and the categories)
  // at the left, the buttons at the right end, level with it.
  const row = page.locator('[data-horde="rec-category-row"]');
  const algorithm = row.getByRole("button", { name: "Algorithm" });
  const forYou = row.getByRole("button", { name: "For you", exact: true });
  await expect(algorithm).toBeVisible();
  await expect(row.getByRole("button", { name: "Refresh" })).toBeVisible();
  // What is above still settles while the page loads: measure until it has.
  await expect(async () => {
    const tabsBox = (await tabs.boundingBox())!;
    const algoBox = (await algorithm.boundingBox())!;
    const chipBox = (await forYou.boundingBox())!;
    expect(algoBox.y).toBeGreaterThan(tabsBox.y + tabsBox.height - 1);
    expect(
      Math.abs(
        algoBox.y + algoBox.height / 2 - (chipBox.y + chipBox.height / 2)
      )
    ).toBeLessThan(8);
    expect(chipBox.x).toBeLessThan(algoBox.x);
  }).toPass({ timeout: 5000 });
  const rowBox = (await row.boundingBox())!;
  // Right aligned: Refresh ends where the row does.
  const refreshBox = (await row
    .getByRole("button", { name: "Refresh" })
    .boundingBox())!;
  expect(
    Math.abs(refreshBox.x + refreshBox.width - (rowBox.x + rowBox.width))
  ).toBeLessThan(2);

  // The seed does not look on YouTube: the note says so, links the admin to
  // the setting, and stays closed once closed.
  const note = page.locator('[data-horde="discover-off-notice"]');
  await expect(note).toContainText("Looking on YouTube is off");
  await expect(note.getByRole("link", { name: "Turn it on" })).toHaveAttribute(
    "href",
    "/settings?tab=library&find=discovery"
  );
  await note.getByRole("button", { name: "Hide this note" }).click();
  await expect(note).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("button", { name: "Algorithm" })).toBeVisible();
  await expect(note).toHaveCount(0);
});

test("a Recommended card's menu adds its video to the queue", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Recommended" }).click();
  const card = page
    .locator("[data-rec-key]")
    .filter({ has: page.locator("[data-horde='video-card']") })
    .first();
  await card.getByRole("button", { name: "Tune recommendations" }).click();
  await page.getByRole("menuitem", { name: "Add to queue" }).click();
  await expect(page.getByText("Added to the queue")).toBeVisible();
  await expect(page.getByText(/^Up next \(1\)$/)).toBeVisible();
});

test("the Recommended tab works without AI", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  // Ranked from the watch history alone: the library's videos are listed.
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
});

test("on a phone a feed card does not reserve a second title line", async ({
  page,
}) => {
  await page.setViewportSize({ width: 430, height: 932 });
  await page.goto("/?channel=Kiln");
  const card = feedCard(page, "Kiln fire");
  await expect(card).toBeVisible();
  const title = await card.getByText("Kiln fire").boundingBox();
  expect(title).not.toBeNull();
  // A one-line title is one line tall (20px), not a reserved two-line box.
  expect(title!.height).toBeLessThan(30);
});

test("on a phone every Continue watching card keeps its outline", async ({
  page,
}) => {
  await page.setViewportSize({ width: 412, height: 915 });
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
          },
        ],
        next_cursor: null,
      },
    })
  );
  await page.goto("/");
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  const row = page.locator("section").filter({
    has: page.getByRole("heading", { name: "Continue watching" }),
  });
  const libraryCard = row.locator("[data-horde='video-card']").first();
  const streamCard = row
    .locator("[data-continue-stream='streamleft1'] .ui-card")
    .first();
  await expect(libraryCard).toBeVisible();
  await expect(streamCard).toBeVisible();
  const outline = (el: Element) => getComputedStyle(el).boxShadow;
  const libraryOutline = await libraryCard.evaluate(outline);
  expect(libraryOutline).not.toBe("none");
  // A streamed video's card is boxed like the library's, not a bare feed row.
  expect(await streamCard.evaluate(outline)).toBe(libraryOutline);
});

test("Continue watching fades out on the side with more to scroll to", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route(/\/api\/history\/continue-streams$/, (route) =>
    route.fulfill({
      json: {
        items: ["streamfade1", "streamfade2"].map((id) => ({
          id,
          url: `https://www.youtube.com/watch?v=${id}`,
          title: `Streamed ${id}`,
          channel: "Stream Channel",
          duration: 3600,
          position_sec: 1800,
        })),
        next_cursor: null,
      },
    })
  );
  await page.goto("/");
  // Recommended's row mixes in the streams.
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  const row = page
    .locator("section")
    .filter({
      has: page.getByRole("heading", { name: "Continue watching" }),
    })
    .locator(".scroll-fade");
  const mask = () => row.evaluate((el) => getComputedStyle(el).maskImage);

  // At the start only the right side has more.
  await expect(row).toHaveAttribute("data-fade-right");
  await expect(row).not.toHaveAttribute("data-fade-left");
  expect(await mask()).toContain("linear-gradient");

  await row.evaluate((el) =>
    el.scrollTo({ left: el.scrollWidth, behavior: "instant" })
  );
  await expect(row).toHaveAttribute("data-fade-left");
  await expect(row).not.toHaveAttribute("data-fade-right");

  // A row that fits has nothing to fade and no mask.
  await page.setViewportSize({ width: 1600, height: 900 });
  await expect(row).not.toHaveAttribute("data-fade-left");
  await expect(row).not.toHaveAttribute("data-fade-right");
  expect(await mask()).toBe("none");
});

test("search keeps YouTube's places while it loads", async ({ page }) => {
  // Force YouTube search on and answer it only when the test says so.
  await page.route("**/api/settings", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: { ...body, youtube_video_search: true },
    });
  });
  // Enough catalog results that YouTube's places fall between cards.
  await page.route("**/api/channels/catalog/search**", (route) =>
    route.fulfill({
      json: {
        channel: null,
        entries: Array.from({ length: 8 }, (_, i) => ({
          id: `harborstr0${i}`,
          url: `https://www.youtube.com/watch?v=harborstr0${i}`,
          title: `Harbor stream ${i}`,
          channel: "Coastal Walks",
          in_library: false,
        })),
        has_more: false,
      },
    })
  );
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/youtube/search**", async (route) => {
    await gate;
    await route.fulfill({ json: YOUTUBE_HARBOR });
  });
  await page.goto("/");
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await (await openSearchBox(page)).fill("Harbor");

  // Mixed results hold YouTube's places with loading cards.
  const results = page.getByRole("region", { name: /^Results/ });
  const items = results.locator('[data-horde="mixed-item"]');
  const placeholders = results.locator('[data-horde="search-placeholder"]');
  await expect(placeholders.first()).toContainText("Searching YouTube…");
  await expect(results).toHaveAttribute("aria-busy", "true");
  const keysNow = () =>
    items.evaluateAll((els) => els.map((el) => el.getAttribute("data-key")));
  const before = await keysNow();
  expect(before.filter((k) => k?.startsWith("slot-"))).toHaveLength(4);

  release();
  await expect(feedCard(results, "Harbor ferry ride")).toBeVisible();
  await expect(placeholders).toHaveCount(0);
  const after = await keysNow();
  // One YouTube result: it takes the first place, the places left empty take
  // the last card (or go, at the very end), and every other card stays put.
  expect(after[before.indexOf("slot-0")]).toBe("yt:ytharbor001");
  const cards = before.filter((k) => !k?.startsWith("slot-"));
  const lastCard = cards[cards.length - 1];
  before.forEach((key, i) => {
    if (key?.startsWith("slot-") || key === lastCard) return;
    expect(after[i]).toBe(key);
  });
  expect(after).toHaveLength(before.length - 3);
});

test("a match shown on a search result leaves no holes in the row", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = (i: number) => `harborstr0${i}`;
  await page.route("**/api/channels/catalog/search**", (route) =>
    route.fulfill({
      json: {
        channel: null,
        entries: Array.from({ length: 8 }, (_, i) => ({
          id: id(i),
          url: `https://www.youtube.com/watch?v=${id(i)}`,
          title: `Harbor stream ${i}, a title that needs its two lines to be read`,
          channel: "Coastal Walks",
          view_count: 6100,
          published_at: i % 2 ? "2026-01-01T00:00:00Z" : null,
          in_library: false,
        })),
        has_more: false,
      },
    })
  );
  // Two matches in one video, as long as they come: words and description.
  await page.route("**/api/ask/search**", (route) =>
    route.fulfill({
      json: {
        items: [true, false].map((inDescription) => ({
          channel_id: 1,
          yt_id: id(1),
          title: "Harbor stream 1",
          start_sec: inDescription ? 0 : 502,
          end_sec: 510,
          in_description: inDescription,
          snippet: "down at the \u0002harbor\u0003 with everybody ".repeat(9),
        })),
        next_cursor: null,
      },
    })
  );
  await page.goto("/?q=harbor");
  const items = page.locator('[data-horde="mixed-item"]');
  const said = items.filter({
    has: page.getByRole("link", { name: "8:22", exact: true }),
  });
  await expect(said).toHaveCount(1);
  await expect(said.getByRole("link", { name: "Description" })).toHaveCount(0);

  // The match is on the card, whose neighbours are at most as tall as two more
  // lines of text make them: no line of theirs stands far from the next.
  await expect(async () => {
    const box = (await said.boundingBox())!;
    const card = (await said
      .locator("[data-horde='feed-card']")
      .boundingBox())!;
    const text = (await said.locator("p.ui-card-foot").boundingBox())!;
    expect(card.height).toBeCloseTo(box.height, 0);
    expect(text.y + text.height).toBeLessThan(card.y + card.height - 8);
    const gaps = await items.evaluateAll((els) =>
      els.flatMap((el) => {
        const lines = [...el.querySelectorAll(".justify-between > *")].map(
          (line) => line.getBoundingClientRect()
        );
        return lines.slice(1).map((line, i) => line.top - lines[i].bottom);
      })
    );
    expect(gaps.length).toBeGreaterThan(8);
    expect(Math.max(...gaps)).toBeLessThan(18);
  }).toPass({ timeout: 5000 });
});

test("a YouTube result's queue button is clear of why it matched", async ({
  page,
}) => {
  await page.route("**/api/channels/catalog/search**", (route) =>
    route.fulfill({
      json: {
        channel: null,
        entries: [
          {
            id: "ferrystream",
            url: "https://www.youtube.com/watch?v=ferrystream",
            title: "Ferry ride",
            channel: "Coastal Walks",
            in_library: false,
            match_reason: { source: "description", snippet: "past the harbor" },
          },
        ],
        has_more: false,
      },
    })
  );
  await page.goto("/?q=harbor");
  const card = feedCard(page, "Ferry ride");
  const why = await card
    .getByRole("button", { name: "Why this video matched" })
    .boundingBox();
  const queue = await card.getByRole("button", { name: /Queue/ }).boundingBox();
  expect(why!.x + why!.width).toBeLessThan(queue!.x);
});

test("in sections, the YouTube heading says it is searching", async ({
  page,
}) => {
  await page.route("**/api/settings", async (route) => {
    // Not the layout picked below: that save can outlast the test.
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({
      response,
      json: { ...body, youtube_video_search: true },
    });
  });
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/api/youtube/search**", async (route) => {
    await gate;
    await route.fulfill({ json: YOUTUBE_HARBOR });
  });
  await page.goto("/");
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await (await openSearchBox(page)).fill("Harbor");
  await page
    .getByRole("group", { name: "Results layout" })
    .getByRole("button", { name: "Sections" })
    .click();
  await expect(
    page.getByRole("button", { name: /^In your library/ })
  ).toHaveAttribute("aria-expanded", "true");
  const heading = page.getByRole("button", { name: /On YouTube/ });
  await expect(heading).toContainText("Searching…");
  const nav = page.getByRole("navigation", { name: "Search results" });
  await expect(
    nav.getByRole("link", { name: /In your library/ })
  ).toBeVisible();

  release();
  await expect(heading).toContainText("1");
  await expect(heading).not.toContainText("Searching…");
  await expect(feedCard(page, "Harbor ferry ride")).toBeVisible();
});

const YOUTUBE_HARBOR = {
  entries: [
    {
      id: "ytharbor001",
      url: "https://www.youtube.com/watch?v=ytharbor001",
      title: "Harbor ferry ride",
      channel: "Coastal Walks",
      in_library: false,
    },
  ],
  has_more: false,
  youtube_video_search_effective: true,
};

test.describe("on a touch phone", () => {
  test.use({
    viewport: { width: 412, height: 839 },
    isMobile: true,
    hasTouch: true,
  });

  test("a card's preview stops once its picture scrolls off the middle", async ({
    page,
  }) => {
    await page.goto("/");
    await page.getByRole("tab", { name: "Library", exact: true }).click();
    const card = videoCard(page, "Paper Kites").first();
    await expect(card).toBeVisible();
    /** Scroll so the picture's top sits `offset` px from the screen's middle. */
    const placePicture = (offset: number) =>
      card.evaluate((el, at) => {
        const frame = el.querySelector("[data-preview-frame]")!;
        const top = frame.getBoundingClientRect().top;
        window.scrollBy(0, top - (window.innerHeight / 2 + at));
      }, offset);

    // The picture over the middle of the screen plays.
    const height = await card
      .locator("[data-preview-frame]")
      .evaluate((el) => el.getBoundingClientRect().height);
    await placePicture(-height / 2);
    await expect(card).toHaveAttribute("data-preview-active", "true");

    // Its title still covers the middle, but the picture has gone past it.
    await placePicture(-height - 20);
    await expect(card).not.toHaveAttribute("data-preview-active", "true");
    await expect(page.locator("[data-preview-active='true']")).toHaveCount(0);
  });
});

for (const secure of [true, false]) {
  test(`selected videos have one way to this device, ${secure ? "in the app" : "as files over plain http"}`, async ({
    page,
  }) => {
    if (!secure) {
      await page.addInitScript(() => {
        Object.defineProperty(window, "isSecureContext", { value: false });
      });
    }
    await page.goto("/");
    await page.getByRole("button", { name: "Select", exact: true }).click();
    const cards = page.locator("[data-horde='video-card'].video-card--feed");
    await cards.nth(0).click();
    await cards.nth(1).click();
    await expect(page.getByText("2 selected")).toBeVisible();
    const save = page.getByRole("button", { name: /^Save (to|as)/ });
    await expect(save).toHaveText(["Save to this device"]);
    const file = secure ? null : page.waitForEvent("download");
    await save.click();
    if (file) await file;
    else {
      await expect(
        page.getByText("Downloading 2 videos for offline viewing")
      ).toBeVisible();
    }
  });
}
