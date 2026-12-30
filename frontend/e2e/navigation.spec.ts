import {
  CSRF_HEADERS,
  ensureNavVisible,
  expect,
  feedCard,
  hasChannelRail,
  hasDesktopPlayerChrome,
  onPhone,
  openChannel,
  openNav,
  openSearchBox,
  settled,
  test,
  videoCard,
} from "./fixtures";

/** Open a card, and say where on the screen it was then. (Not before: the click
 *  itself may scroll it, on a busy machine more than once.) */
async function openFrom(card: import("@playwright/test").Locator) {
  await card.evaluate((el) =>
    el.addEventListener(
      "click",
      () =>
        Object.assign(window, {
          openedFrom: Math.round(el.getBoundingClientRect().top),
        }),
      { capture: true, once: true }
    )
  );
  await card.getByRole("link").first().click();
  return card
    .page()
    .evaluate(() => (window as unknown as { openedFrom: number }).openedFrom);
}

/** Report a ready AI backend, so the home page offers its Recommended tab. */
async function withReadyAi(page: import("@playwright/test").Page) {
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
}

test("nav reaches every primary page and legacy routes redirect", async ({
  page,
}) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(page.locator("[data-horde='nav']")).toBeVisible();
  await ensureNavVisible(page);
  await expect(page.getByRole("link", { name: /^Import\b/ })).toContainText(
    "1"
  );
  await expect(page.getByRole("link", { name: /^Download\b/ })).toContainText(
    "1"
  );

  await openNav(page, "Playlists");
  await expect(
    page.getByRole("heading", { name: "Playlists", level: 1 })
  ).toBeVisible();

  await openNav(page, "History");
  await expect(
    page.getByRole("heading", { name: "History", level: 1 })
  ).toBeVisible();

  await openNav(page, "Download");
  await expect(
    page.getByRole("heading", { name: "Download", level: 1 })
  ).toBeVisible();

  await openNav(page, "Import");
  await expect(
    page.getByRole("heading", { name: "Import", level: 1 })
  ).toBeVisible();

  await openNav(page, "Settings");
  await expect(
    page.getByRole("heading", { name: "Settings", level: 1 })
  ).toBeVisible();

  await page.getByRole("link", { name: "HORDE" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();

  await page.goto("/review");
  await expect(page).toHaveURL(/\/import$/);
  await expect(
    page.getByRole("heading", { name: "Import", level: 1 })
  ).toBeVisible();

  await page.goto("/playlists/4");
  await expect(page).toHaveURL(/\/playlists\?open=4$/);
  await expect(
    page.getByRole("heading", { name: "Playlists", level: 1 })
  ).toBeVisible();

  await page.goto("/setup");
  await expect(page).toHaveURL(/\/$/);
  await ensureNavVisible(page);
  await expect(
    page.getByRole("link", { name: "Home", exact: true })
  ).toBeVisible();
});

// The logo and Home mean "start over on the home page", not just "/": a
// channel, a tag or a search must not survive the click.
test("the logo leaves a channel page for the base home page", async ({
  page,
}) => {
  await page.goto("/?channel=Kiln");
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toBeVisible();

  await page.getByRole("link", { name: "HORDE" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toHaveCount(0);
});

test("Home leaves a channel opened from the rail", async ({ page }) => {
  test.skip(!hasChannelRail(page), "the channel rail is desktop only");
  await page.goto("/");
  await openChannel(page, "Kiln");
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toBeVisible();
  await expect(page).toHaveURL(/\/\?channel=Kiln$/);

  await openNav(page, "Home");
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toHaveCount(0);
});

// Part of issue 280: the rail opened a channel in page state only, so a reload
// or Back landed on the home page.
test("a channel opened from the rail survives a reload and Back", async ({
  page,
}) => {
  test.skip(!hasChannelRail(page), "the channel rail is desktop only");
  const title = (name: string) =>
    page.getByRole("heading", { name: new RegExp(`^${name}`), level: 1 });
  await page.goto("/");
  await openChannel(page, "Kiln");
  await expect(title("Kiln")).toBeVisible();
  await page.reload();
  await expect(title("Kiln")).toBeVisible();

  // Back from another page, then from another channel.
  await openNav(page, "History");
  await expect(title("History")).toBeVisible();
  await page.goBack();
  await expect(title("Kiln")).toBeVisible();
  await openChannel(page, "Northwind");
  await expect(title("Northwind")).toBeVisible();
  await page.goBack();
  await expect(title("Kiln")).toBeVisible();

  // Both ways out leave no channel in the address.
  await page.getByRole("button", { name: "All channels" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(title("Home")).toBeVisible();
  await openChannel(page, "Kiln");
  await expect(title("Kiln")).toBeVisible();
  await (await openSearchBox(page)).fill("Aurora");
  await expect(page).toHaveURL("/?q=Aurora");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(title("Kiln")).toHaveCount(0);
});

/** Kiln as a YouTube channel with `count` uploads, handed over 30 at a time;
 *  returns the offsets asked for. The suite is offline. */
async function stubLongChannel(page: import("@playwright/test").Page) {
  const url = "https://www.youtube.com/@kiln";
  const uploads = Array.from({ length: 150 }, (_, i) => {
    const id = `kiln${String(i).padStart(7, "0")}`;
    return {
      id,
      url: `https://www.youtube.com/watch?v=${id}`,
      title: `Kiln upload ${i + 1}.`,
      duration: 600,
      in_library: false,
      // As popular as they are new, so both sorts give this order.
      view_count: 1000 - i,
      like_count: 1,
      dislike_count: 0,
      published_at: new Date(Date.UTC(2024, 0, 200 - i)).toISOString(),
    };
  });
  await page.route(/\/api\/channels(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const rows = (await response.json()) as { channel: string }[];
    await route.fulfill({
      response,
      json: rows.map((row) =>
        row.channel === "Kiln" ? { ...row, channel_url: url } : row
      ),
    });
  });
  const offsets: number[] = [];
  await page.route(/\/api\/channels\/feed\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const offset = Number(params.get("offset") ?? 0);
    offsets.push(offset);
    await route.fulfill({
      json: {
        channel: "Kiln",
        channel_url: url,
        entries: uploads.slice(offset, offset + 30),
        has_more: offset + 30 < uploads.length,
        from_catalog: true,
      },
    });
  });
  await page.route(/\/api\/preview\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "offline", code: "x" } })
  );
  return offsets;
}

test("Back returns to the place in a long channel page", async ({ page }) => {
  const offsets = await stubLongChannel(page);
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  if (hasChannelRail(page)) await openChannel(page, "Kiln");
  else await page.goto("/?channel=Kiln");
  await expect(feedCard(page, "Kiln upload 1.")).toBeVisible();
  const sort = page.getByRole("button", { name: "Feed sort" });
  await sort.click();
  await page.getByRole("option", { name: "Popular" }).click();
  const reach = async (title: string) => {
    await expect(async () => {
      await page.evaluate(() =>
        window.scrollTo(0, document.documentElement.scrollHeight)
      );
      await expect(feedCard(page, title)).toHaveCount(1, { timeout: 500 });
    }).toPass();
  };
  await reach("Kiln upload 95.");
  const card = feedCard(page, "Kiln upload 80.");
  await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const top = () =>
    card.evaluate((el) => Math.round(el.getBoundingClientRect().top));
  const left = await openFrom(card);
  await expect(page).toHaveURL(/\/watch\?/);
  await expect(page.locator("[data-horde='feed-card']")).toHaveCount(0);

  const pages = offsets.filter((o) => o > 0).length;
  await page.goBack();
  await expect(card).toBeInViewport();
  await expect(sort).toContainText("Popular");
  expect(Math.abs((await top()) - left)).toBeLessThan(80);
  // Shown from what was loaded, not asked for page by page again.
  expect(offsets.filter((o) => o > 0).length).toBe(pages);

  // Opened again, not gone back to: it starts at the top, like any page.
  if (!hasChannelRail(page)) return;
  await page.getByRole("button", { name: "All channels" }).click();
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  await openChannel(page, "Kiln");
  await expect(sort).toContainText("Recent");
  await expect(page.locator("[data-horde='feed-card']")).toHaveCount(31);
});

test("Back finds the place after a stream said where its channel lives", async ({
  page,
}) => {
  await stubLongChannel(page);
  // Subscribed to by @handle, and nothing of it downloaded that says so.
  await page.unroute(/\/api\/channels(\?.*)?$/);
  await page.request.put("/api/follows", {
    headers: CSRF_HEADERS,
    data: {
      channel_url: "https://www.youtube.com/@kiln",
      channel_name: "Kiln",
      notify: false,
    },
  });
  // The stream itself names the channel's other address, as yt-dlp does.
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "kiln0000079",
        title: "Kiln upload 80.",
        channel: "Kiln",
        channel_url: "https://www.youtube.com/channel/UCkilnkilnkilnkilnkilnki",
        source_url: "https://www.youtube.com/watch?v=kiln0000079",
        duration: 600,
        subtitles: [],
        available_presets: [],
      },
    })
  );
  await page.goto("/?channel=Kiln");
  await expect(feedCard(page, "Kiln upload 1.")).toBeVisible();
  await expect(async () => {
    await page.evaluate(() =>
      window.scrollTo(0, document.documentElement.scrollHeight)
    );
    await expect(feedCard(page, "Kiln upload 95.")).toHaveCount(1, {
      timeout: 500,
    });
  }).toPass();
  const card = feedCard(page, "Kiln upload 80.");
  await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
  await card.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/watch\?/);
  await expect
    .poll(() => page.evaluate(() => localStorage.getItem("horde.channelUrls")))
    .toContain("UCkiln");

  await page.goBack();
  await expect(card).toBeInViewport();
});

test("the arrow under a video leads back to where it was opened", async ({
  page,
}) => {
  await page.goto("/");
  const phone = await onPhone(page);
  const arrow = phone
    ? page.getByRole("menuitem", { name: /^Back/ })
    : page.locator("[data-horde='watch-actions'] a").first();
  /** On a phone the arrow is an item of the ••• menu. */
  const showArrow = async () => {
    if (phone) await page.getByTitle("More actions").click();
  };
  await stubLongChannel(page);
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "kiln0000024",
        title: "Kiln upload 25.",
        channel: "Kiln",
        channel_url: "https://www.youtube.com/@kiln",
        source_url: "https://www.youtube.com/watch?v=kiln0000024",
        duration: 600,
        subtitles: [],
        available_presets: [],
      },
    })
  );
  await page.goto("/?channel=Kiln");
  const card = feedCard(page, "Kiln upload 25.");
  await expect(card).toBeVisible();
  await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const top = () =>
    card.evaluate((el) => Math.round(el.getBoundingClientRect().top));
  const left = await openFrom(card);
  await showArrow();
  await expect(arrow).toHaveAccessibleName("Back");
  await arrow.click();
  await expect(card).toBeInViewport();
  expect(Math.abs((await top()) - left)).toBeLessThan(80);
  // It went back, not on to another page: Forward is the video again.
  await page.goForward();
  await expect(page).toHaveURL(/\/watch\?/);
  const stream = page.url();

  await page.goto("/history");
  await page
    .getByRole("link", { name: /Aurora Drift/ })
    .first()
    .click();
  await showArrow();
  await expect(arrow).toHaveAccessibleName("Back");
  await arrow.click();
  await expect(page).toHaveURL(/\/history$/);

  // Opened by its address: the library, or the channel of a stream.
  await page
    .getByRole("link", { name: /Aurora Drift/ })
    .first()
    .click();
  await expect(page).toHaveURL(/\/watch\/\d+$/);
  const video = page.url();
  await page.goto("/playlists");
  await page.goto(video);
  await showArrow();
  await expect(arrow).toHaveAccessibleName("Back to library");
  await arrow.click();
  await expect(page).toHaveURL(/\/$/);
  await page.goto(stream);
  await showArrow();
  await arrow.click();
  await expect(page).toHaveURL(/\/\?channel=Kiln$/);
});

/** Recommended with 120 picks, handed over 24 at a time and in another order
 *  at every new first page, as after watching something. */
async function stubLongRecommended(page: import("@playwright/test").Page) {
  const picks = Array.from({ length: 120 }, (_, i) => {
    const id = `pick${String(i).padStart(7, "0")}`;
    return {
      key: id,
      source: "new",
      reason: { kind: "new_channel", text: "New channel for you" },
      stream: {
        id,
        url: `https://www.youtube.com/watch?v=${id}`,
        title: `Pick ${i + 1}.`,
        channel: "Kiln",
        duration: 600,
        in_library: false,
        youtube_watched: false,
      },
    };
  });
  let ranked = 0;
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    const params = new URL(route.request().url()).searchParams;
    const offset = Number(params.get("cursor") ?? 0);
    if (offset === 0) ranked += 1;
    const order = [...picks.slice(ranked * 7), ...picks.slice(0, ranked * 7)];
    const next = offset + 24;
    await route.fulfill({
      json: {
        items: order.slice(offset, next),
        next_cursor: next < order.length ? String(next) : null,
        status: { enabled: true, gathering: false, backing_off: false },
        more: "none",
        categories: [],
        mix: [],
        blocked: [],
      },
    });
  });
  await page.route(/\/api\/preview\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "offline", code: "x" } })
  );
}

test("Back returns to the place in Recommended, the cards as they were", async ({
  page,
}) => {
  await page.clock.install();
  await stubLongRecommended(page);
  await page.goto("/");
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  const cards = page.locator("[data-rec-key]");
  await expect(cards.first()).toBeVisible();
  await expect(async () => {
    await page.evaluate(() =>
      window.scrollTo(0, document.documentElement.scrollHeight)
    );
    expect(await cards.count()).toBeGreaterThan(72);
  }).toPass();
  const keys = () =>
    cards.evaluateAll((els) => els.map((el) => el.dataset.recKey));
  const card = cards.nth(60);
  await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
  const key = await card.getAttribute("data-rec-key");
  const top = () =>
    page
      .locator(`[data-rec-key="${key}"]`)
      .evaluate((el) => Math.round(el.getBoundingClientRect().top));
  // More may load while the card is brought into view.
  const before = await keys();
  const left = await openFrom(card);
  await expect(page).toHaveURL(/\/watch\?/);
  await expect(cards).toHaveCount(0);

  // A long video: longer than lists are otherwise kept.
  await page.clock.fastForward("20:00");
  await page.goBack();
  await expect(cards.first()).toBeAttached();
  for (const wait of [0, 500]) {
    // Nor does a new first page come in later.
    await page.waitForTimeout(wait);
    expect((await keys()).slice(0, 61)).toEqual(before.slice(0, 61));
    expect(Math.abs((await top()) - left)).toBeLessThan(80);
  }

  // Another tab and this one again asks anew, as it did.
  await page.getByRole("tab", { name: "Library", exact: true }).click();
  await expect(cards).toHaveCount(0);
  await page.getByRole("tab", { name: "Recommended", exact: true }).click();
  await expect(cards.first()).not.toHaveAttribute("data-rec-key", before[0]!);
});

/** A search with 40 results to stream and 45 on YouTube, 20 at a time. */
async function stubLongSearch(page: import("@playwright/test").Page) {
  const entries = (kind: string, count: number) =>
    Array.from({ length: count }, (_, i) => {
      const id = `${kind}${String(i).padStart(11 - kind.length, "0")}`;
      return {
        id,
        url: `https://www.youtube.com/watch?v=${id}`,
        title: `Harbor ${kind} ${i + 1}.`,
        channel: "Coastal Walks",
        in_library: false,
      };
    });
  const streams = entries("stream", 40);
  const videos = entries("video", 45);
  await page.route("**/api/settings", async (route) => {
    // Not the layout picked in the test: that save can outlast it.
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), youtube_video_search: true },
    });
  });
  await page.route("**/api/channels/catalog/search**", (route) =>
    route.fulfill({
      json: { channel: null, entries: streams, has_more: false },
    })
  );
  await page.route("**/api/youtube/search**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const offset = Number(params.get("offset") ?? 0);
    return route.fulfill({
      json: {
        entries: videos.slice(offset, offset + 20),
        has_more: offset + 20 < videos.length,
        youtube_video_search_effective: true,
      },
    });
  });
  await page.route(/\/api\/preview\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "offline", code: "x" } })
  );
}

for (const layout of ["Mixed", "Sections"]) {
  test(`Back returns to the place in the search results, ${layout}`, async ({
    page,
  }) => {
    await page.clock.install();
    await stubLongSearch(page);
    await page.goto("/");
    await expect(videoCard(page, "Kiln fire")).toBeVisible();
    await (await openSearchBox(page)).fill("Harbor");
    await page
      .getByRole("group", { name: "Results layout" })
      .getByRole("button", { name: layout })
      .click();
    await expect(feedCard(page, "Harbor video 20.")).toBeAttached();
    await page.getByRole("button", { name: "Load more" }).click();
    const card = feedCard(page, "Harbor video 35.");
    await expect(card).toBeAttached();
    // One that starts folded, and one that starts open.
    const section = page.getByRole("button", {
      name: layout === "Mixed" ? /^Rest of your/ : /^Available to stream/,
    });
    await section.click();
    const open = layout === "Mixed" ? "true" : "false";
    await expect(section).toHaveAttribute("aria-expanded", open);

    const shown = () => page.locator("main h3").allTextContents();
    const top = () =>
      card.evaluate((el) => Math.round(el.getBoundingClientRect().top));
    await card.evaluate((el) => el.scrollIntoView({ block: "center" }));
    const before = await shown();
    const left = await openFrom(card);
    await expect(page).toHaveURL(/\/watch\?/);
    await expect(section).toHaveCount(0);

    // A long video: longer than the lists are otherwise kept.
    await page.clock.fastForward("20:00");
    await page.goBack();
    await expect(section).toHaveAttribute("aria-expanded", open);
    for (const wait of [0, 1500]) {
      // Nor does a late answer move it.
      await page.waitForTimeout(wait);
      expect(await shown()).toEqual(before);
      expect(Math.abs((await top()) - left)).toBeLessThan(80);
    }
  });
}

test("a window made narrow and wide again keeps the channel rail open", async ({
  page,
}) => {
  test.skip(!hasChannelRail(page), "the channel rail is desktop only");
  await page.goto("/");
  const rail = page.getByPlaceholder("Search channels");
  await expect(rail).toBeVisible();
  const wide = page.viewportSize()!;
  await page.setViewportSize({ width: 1000, height: wide.height });
  await expect(rail).toBeHidden();
  await page.getByRole("button", { name: "Expand channels" }).click();
  await expect(rail).toBeVisible();
  await page.getByRole("button", { name: "Collapse sidebar" }).click();
  await expect(rail).toBeHidden();

  await page.setViewportSize(wide);
  await expect(rail).toBeVisible();
  // Nor was it saved for the next visit.
  await settled(page);
  await page.reload();
  await expect(rail).toBeVisible();
});

test("the folded channel rail takes no room from the page", async ({
  page,
}) => {
  test.skip(!hasChannelRail(page), "the channel rail is desktop only");
  await page.goto("/");
  const left = async (locator: import("@playwright/test").Locator) =>
    (await locator.boundingBox())!.x;
  const collapse = page.getByRole("button", { name: "Collapse sidebar" });
  const expand = page.getByRole("button", { name: "Expand channels" });
  await collapse.focus();
  await page.keyboard.press("Enter");
  // The focus goes along with the arrow, both ways.
  await expect(expand).toBeFocused();
  const card = page.locator("#home-panel [data-horde='video-card']").first();
  const logo = page.getByRole("link", { name: "HORDE" });
  await expect
    .poll(async () => Math.round((await left(card)) - (await left(logo))))
    .toBe(0);
  expect(await left(expand)).toBeCloseTo(await left(card), 0);
  await page.keyboard.press("Enter");
  await expect(collapse).toBeFocused();
});

test("a modified click on Home leaves this tab's channel open", async ({
  page,
  context,
}) => {
  test.skip(!hasChannelRail(page), "the channel rail is desktop only");
  await page.goto("/");
  await openChannel(page, "Kiln");
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toBeVisible();

  // Ctrl/Cmd-click opens a new tab; this tab must not be reset.
  const opened = context.waitForEvent("page");
  await page
    .getByRole("link", { name: "HORDE" })
    .click({ modifiers: ["ControlOrMeta"] });
  await (await opened).close();
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toBeVisible();
});

test("Home clears the search and its results", async ({ page }) => {
  await page.goto("/");
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  const box = await openSearchBox(page);
  await box.fill("Aurora");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  const heading = page.getByRole("region", { name: /^Results/ });
  await expect(heading).toBeVisible();

  await openNav(page, "Home");
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(heading).toHaveCount(0);
  await expect(await openSearchBox(page)).toHaveValue("");
});

test("a search survives a reload, Back and Forward", async ({ page }) => {
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  const entries = () => page.evaluate(() => window.history.length);
  const start = await entries();
  const results = page.getByRole("region", { name: /^Results/ });
  const searched = async (query: string, title: string) => {
    await expect(videoCard(results, title)).toBeVisible();
    await expect(page).toHaveURL(`/?q=${query.replace(" ", "+")}`);
    await expect(await openSearchBox(page)).toHaveValue(query);
  };

  // Typed with pauses, so results load on the way: still one entry in all.
  const box = await openSearchBox(page);
  await box.pressSequentially("Aurora", { delay: 20 });
  await searched("Aurora", "Aurora Drift");
  await box.pressSequentially(" Drift", { delay: 400 });
  await searched("Aurora Drift", "Aurora Drift");
  expect(await entries()).toBe(start + 1);

  await page.reload();
  await searched("Aurora Drift", "Aurora Drift");

  // Back from a result, then out of the search and into it again.
  await videoCard(results, "Aurora Drift").click();
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  await page.goBack();
  await searched("Aurora Drift", "Aurora Drift");
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await expect(results).toHaveCount(0);
  // (On a phone the box closed with it. Opened again, it would be the newest
  // thing Back can close, with nothing to go forward to.)
  if (hasDesktopPlayerChrome(page))
    await expect(await openSearchBox(page)).toHaveValue("");
  else
    await expect(
      page.getByRole("button", { name: "Search", exact: true })
    ).toBeVisible();
  await page.goForward();
  await searched("Aurora Drift", "Aurora Drift");
});

test("leaving a search takes it out of the address", async ({ page }) => {
  const results = page.getByRole("region", { name: /^Results/ });
  await page.goto("/?q=Aurora");
  await expect(videoCard(results, "Aurora Drift")).toBeVisible();

  // Emptying the box, then searching again: the same entry.
  const box = await openSearchBox(page);
  await expect(box).toHaveValue("Aurora");
  await box.fill("");
  await expect(page).toHaveURL(/\/$/);
  await expect(results).toHaveCount(0);
  await box.fill("Paper");
  await expect(videoCard(results, "Paper Kites")).toBeVisible();
  await expect(page).toHaveURL("/?q=Paper");

  // A home tab leaves the search for that tab; Back returns to it.
  await page.getByRole("tab", { name: "Library", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(results).toHaveCount(0);
  const emptied = await openSearchBox(page);
  await expect(emptied).toHaveValue("");
  if (!hasDesktopPlayerChrome(page)) {
    // On a phone Back closes the box first.
    await page.goBack();
    await expect(emptied).toHaveCount(0);
  }
  await page.goBack();
  await expect(videoCard(results, "Paper Kites")).toBeVisible();
  await expect(await openSearchBox(page)).toHaveValue("Paper");

  // So does a channel.
  if (hasChannelRail(page)) {
    await openChannel(page, "Kiln");
    await expect(page).toHaveURL("/?channel=Kiln");
    await expect(
      page.getByRole("heading", { name: /^Kiln/, level: 1 })
    ).toBeVisible();
    await expect(await openSearchBox(page)).toHaveValue("");
    await page.goBack();
    await expect(videoCard(results, "Paper Kites")).toBeVisible();
  }

  // Home, then Back.
  await openNav(page, "Home");
  await expect(page).toHaveURL(/\/$/);
  await expect(results).toHaveCount(0);
  await page.goBack();
  await expect(videoCard(results, "Paper Kites")).toBeVisible();
});

test("a search on a tag page keeps the tag", async ({ page }) => {
  await page.goto("/?tag=ambient");
  const title = page.getByRole("heading", { name: "#ambient", level: 1 });
  await expect(title).toBeVisible();
  const box = page.getByPlaceholder("Search", { exact: true });
  if (hasChannelRail(page)) await box.fill("Aurora");
  else {
    // The phone's Search button starts a search of everything.
    await openSearchBox(page);
    await expect(page).toHaveURL(/\/$/);
    return;
  }
  await expect(page).toHaveURL("/?tag=ambient&q=Aurora");
  await expect(title).toBeVisible();
  await page.reload();
  await expect(title).toBeVisible();
  await expect(box).toHaveValue("Aurora");
});

test("Home keeps the Recommended tab", async ({ page }) => {
  await withReadyAi(page);
  await page.goto("/");
  const recommended = page.getByRole("tab", {
    name: "Recommended",
    exact: true,
  });
  await recommended.click();
  await expect(recommended).toHaveAttribute("data-liquid-active", "true");

  await openChannel(page, "Kiln");
  await expect(
    page.getByRole("heading", { name: /^Kiln/, level: 1 })
  ).toBeVisible();

  await openNav(page, "Home");
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
  await expect(recommended).toHaveAttribute("data-liquid-active", "true");
});

test("narrow screens open the nav from the menu button", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "Home", exact: true })
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Toggle navigation menu" }).click();
  await page.getByRole("link", { name: "History", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "History", level: 1 })
  ).toBeVisible();
});

test("an unknown URL shows the 404 page with a way home", async ({ page }) => {
  await page.goto("/no/such/page");
  await expect(page.locator("[data-horde='nav']")).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Page not found", level: 1 })
  ).toBeVisible();
  await expect(page.getByText("/no/such/page")).toBeVisible();
  await page.getByRole("link", { name: "Go to library" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
});

// A real render-time failure without any test hook in production code: the
// History route is a lazy chunk, so blocking its download makes React.lazy
// throw while rendering, exactly as a deploy-while-open or flaky network would.
// The service worker would answer the chunk request itself, bypassing
// page.route, so it is blocked here to make the failure deterministic.
test.describe("route render failure", () => {
  test.use({ serviceWorkers: "block" });

  test("a route that fails to render shows the error page and recovers on navigation", async ({
    page,
  }) => {
    await page.goto("/");
    await expect(
      page.getByRole("heading", { name: "Home", level: 1 })
    ).toBeVisible();
    await page.route(/\/assets\/History-.*\.js/, (route) => route.abort());

    let loads = 0;
    page.on("load", () => (loads += 1));
    await openNav(page, "History");
    const alert = page.locator("[data-horde='error-boundary']");
    await expect(alert).toBeVisible();
    await expect(
      alert.getByRole("heading", { name: "This page could not be loaded" })
    ).toBeVisible();
    await expect(alert.getByRole("button", { name: "Reload" })).toBeVisible();
    await expect(alert.getByRole("link", { name: "Go home" })).toBeVisible();
    await alert.getByText("Error details").click();
    await expect(alert.locator("pre")).toContainText("dynamically imported");
    // A failed chunk gets exactly one automatic hard reload; the second failure
    // shows the fallback instead of looping.
    expect(loads).toBe(1);
    // The shell survives, so the user can simply navigate elsewhere.
    await openNav(page, "Playlists");
    await expect(alert).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: "Playlists", level: 1 })
    ).toBeVisible();
  });
});

test("the search box offers recent searches, newest first", async ({
  page,
}) => {
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  const box = await openSearchBox(page);
  await box.fill("Cedar");
  await box.press("Enter");
  await box.fill("Aurora");
  await box.press("Enter");

  // An empty, focused box lists them under it.
  await box.fill("");
  const recent = page.getByRole("list", { name: "Recent searches" });
  await expect(
    recent.getByRole("button", { name: /^(Aurora|Cedar)$/ })
  ).toHaveText(["Aurora", "Cedar"]);
  // Typing hides them: the results are below.
  await box.fill("P");
  await expect(recent).toHaveCount(0);
  await box.fill("");

  // A recent search runs again when picked.
  await recent.getByRole("button", { name: "Cedar", exact: true }).click();
  await expect(box).toHaveValue("Cedar");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  await expect(recent).toHaveCount(0);

  // And can be taken off the list.
  await box.fill("");
  await box.focus();
  await recent
    .getByRole("button", { name: "Remove “Aurora” from recent searches" })
    .click();
  await expect(
    recent.getByRole("button", { name: /^(Aurora|Cedar)$/ })
  ).toHaveText(["Cedar"]);
});

test("opening a result keeps its search, and the list scrolls past four", async ({
  page,
}) => {
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: {
      ui: { search_history: ["one", "two", "three", "four", "five", "six"] },
    },
  });
  expect(saved.ok()).toBe(true);
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  const box = await openSearchBox(page);
  await box.focus();
  const recent = page.getByRole("list", { name: "Recent searches" });
  await expect(recent.getByRole("listitem")).toHaveCount(6);
  // About four rows show; the rest scroll inside the box.
  const fit = await recent.evaluate((el) => {
    const row = el.querySelector("li")!.getBoundingClientRect().height;
    return {
      rows: el.clientHeight / row,
      scrolls: el.scrollHeight > el.clientHeight,
    };
  });
  expect(fit.rows).toBeGreaterThan(3.5);
  expect(fit.rows).toBeLessThanOrEqual(4.5);
  expect(fit.scrolls).toBe(true);

  // Typed without Enter, then a result opened: the search is kept.
  await box.fill("Paper");
  await videoCard(page, "Paper Kites").first().click();
  await expect(
    page.getByRole("heading", { name: "Paper Kites", level: 1 })
  ).toBeVisible();
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  const again = await openSearchBox(page);
  await again.focus();
  await expect(recent.getByRole("listitem").first()).toHaveText("Paper");
});

test("the recent searches stay on a narrow phone's screen", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 780 });
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ui: { search_history: ["cedar strip canoe build", "aurora"] } },
  });
  expect(saved.ok()).toBe(true);
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  const box = await openSearchBox(page);
  await box.focus();
  const panel = page.locator("[data-horde='search-history']");
  await expect(panel).toBeVisible();
  const r = (await panel.boundingBox())!;
  expect(r.x).toBeGreaterThanOrEqual(0);
  expect(r.x + r.width).toBeLessThanOrEqual(360);
});

/**
 * Ancestors of `el` that are a backdrop root: a blurred menu inside one blurs
 * only that element, and the page shows through the menu sharp. These are
 * the triggers in Filter Effects 2 (backdrop-filter, filter, opacity, mask,
 * clip-path, mix-blend-mode, and will-change naming one of them).
 */
async function backdropRootAncestors(el: import("@playwright/test").Locator) {
  return el.evaluate((node) => {
    const found: string[] = [];
    for (let n = node.parentElement; n; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (
        cs.backdropFilter !== "none" ||
        cs.filter !== "none" ||
        Number(cs.opacity) < 1 ||
        cs.maskImage !== "none" ||
        cs.clipPath !== "none" ||
        cs.mixBlendMode !== "normal" ||
        /filter|opacity|mask|clip-path|mix-blend-mode/.test(cs.willChange)
      ) {
        found.push(n.dataset.horde ?? n.tagName.toLowerCase());
      }
    }
    return found;
  });
}

test("the search box keeps its room on a phone with large text", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const brand = page.getByRole("link", { name: "HORDE" });
  const box = page.getByRole("searchbox", { name: "Search library" });
  const width = async () => (await box.boundingBox())!.width;

  await page.goto("/");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect.poll(width).toBeGreaterThan(150);
  await expect(brand).toBeVisible();

  await page.evaluate(() =>
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ fontSize: "xl", textSize: "xl" })
    )
  );
  await page.goto("/");
  await expect(brand).toBeVisible();
  await page.getByRole("button", { name: "Search", exact: true }).click();
  // The name makes room for the words being typed, and comes back after.
  await expect.poll(width).toBeGreaterThan(190);
  await expect(brand).toBeHidden();
  await page.getByRole("button", { name: "Close search" }).click();
  await expect(brand).toBeVisible();
});

test("menus from the top bar blur the page behind them, not just the bar", async ({
  page,
}) => {
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ui: { search_history: ["aurora"] } },
  });
  expect(saved.ok()).toBe(true);
  await page.goto("/");
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();

  const box = await openSearchBox(page);
  await box.focus();
  const recent = page.locator("[data-horde='search-history']");
  await expect(recent).toBeVisible();
  expect(
    await recent.evaluate((el) => getComputedStyle(el).backdropFilter)
  ).toContain("blur");
  expect(await backdropRootAncestors(recent)).toEqual([]);

  // A wide screen's account menu hangs from the bar too (a phone lists the
  // account in the ☰ menu, which is outside the bar).
  if (test.info().project.name === "app") {
    await page.locator("[data-horde='account-menu']").click();
    const menu = page.getByRole("menu", { name: "Account" });
    await expect(menu).toBeVisible();
    expect(await backdropRootAncestors(menu)).toEqual([]);
  }

  // The bar still blurs what scrolls under it, from a layer behind its
  // contents rather than the header itself.
  const bar = page.locator("header[data-horde='nav']");
  expect(
    await bar.evaluate((h) => getComputedStyle(h, "::before").backdropFilter)
  ).toContain("blur");
});

test("going Back to a video does not keep a half-typed search", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  const heading = page.getByRole("heading", { name: "Aurora Drift", level: 1 });
  await expect(heading).toBeVisible();
  // Typing takes the search home; Back returns to the video with it typed.
  const box = await openSearchBox(page);
  await box.fill("aur");
  await expect(page).toHaveURL("/?q=aur");
  await page.goBack();
  await expect(heading).toBeVisible();
  // Give a (debounced) save the time it would take.
  await page.waitForTimeout(1500);
  const settings = await (await page.request.get("/api/settings")).json();
  expect(settings.ui?.search_history ?? []).not.toContain("aur");
});
