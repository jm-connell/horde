import { devices, type CDPSession, type Page } from "@playwright/test";
import {
  CSRF_HEADERS,
  expect,
  morphDone,
  queuedJobId,
  streamQueueEvents,
  test,
  videoCard,
} from "./fixtures";

// The installed iOS app: a phone with touch, launched from the home screen
// (iOS reports that as `navigator.standalone`).
test.use({
  viewport: { width: 390, height: 844 },
  userAgent: devices["iPhone 13"].userAgent,
  isMobile: true,
  hasTouch: true,
});

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "standalone", {
      get: () => true,
      configurable: true,
    });
  });
});

/** A one-finger drag through `points` as real touch events. */
async function drag(cdp: CDPSession, points: [number, number][]) {
  const [first, ...rest] = points;
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchStart",
    touchPoints: [{ x: first[0], y: first[1] }],
  });
  for (const [x, y] of rest) {
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove",
      touchPoints: [{ x, y }],
    });
  }
  await cdp.send("Input.dispatchTouchEvent", {
    type: "touchEnd",
    touchPoints: [],
  });
}

const rightwards = (x0: number, x1: number, y: number): [number, number][] =>
  Array.from({ length: 8 }, (_, i) => [x0 + ((x1 - x0) * (i + 1)) / 8, y]);

const downwards = (x: number, y0: number, y1: number): [number, number][] =>
  Array.from({ length: 8 }, (_, i) => [x, y0 + ((y1 - y0) * (i + 1)) / 8]);

/** Set a flag on the page; a reload clears it. */
async function mark(page: Page) {
  await page.evaluate(() => {
    (window as Window & { kept?: boolean }).kept = true;
  });
}
const kept = (page: Page) =>
  page.evaluate(() => (window as Window & { kept?: boolean }).kept === true);

/** Open `path` as the installed app would show it. Chromium cannot emulate
 *  `display-mode: standalone`, so this applies the part of the app's
 *  standalone CSS that matters here: without it, a horizontal drag is
 *  Chromium's own swipe-to-go-back, not the app's. */
async function launch(page: Page, path: string) {
  await page.goto(path);
  await page.addStyleTag({
    content: "html, body { overscroll-behavior: none; }",
  });
}

/** The tab bar leaves while the page scrolls down: bring it back. */
async function scrollUpABit(page: Page) {
  // The scroll before this one is reported with the next frame, and the browser
  // would make one move of both.
  await page.evaluate(
    () =>
      new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done))
      )
  );
  await page.evaluate(() => window.scrollBy(0, -20));
  await expect(page.locator("[data-horde='tab-bar']")).toBeInViewport({
    ratio: 1,
  });
}

async function openFirstVideo(page: Page) {
  await launch(page, "/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  // Touches during the card's grow-into-the-player transition are dropped.
  await morphDone(page);
}

test("a swipe from the left edge goes back", async ({ page }) => {
  await openFirstVideo(page);
  const cdp = await page.context().newCDPSession(page);
  // Start below the player, on the page itself.
  await drag(cdp, [[4, 760], ...rightwards(4, 200, 760)]);
  await expect(page).toHaveURL(/\/$/);
});

test("a short or vertical edge swipe stays on the page", async ({ page }) => {
  await openFirstVideo(page);
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[4, 760], ...rightwards(4, 50, 760)]);
  await expect(page.locator("[data-horde='edge-swipe-back']")).toHaveCount(0);
  await drag(cdp, [
    [4, 760],
    [8, 700],
    [10, 600],
    [12, 500],
  ]);
  // A swipe that starts away from the edge is the page's, too.
  await drag(cdp, [[120, 760], ...rightwards(120, 380, 760)]);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/watch\//);
});

test("dragging the scrub bar from its left end seeks, not goes back", async ({
  page,
}) => {
  await openFirstVideo(page);
  const bar = page.getByRole("slider", { name: "Seek" }).locator("..");
  const box = await bar.boundingBox();
  // On a phone the bar starts inside the edge zone.
  expect(box!.x).toBeLessThan(24);
  const x = box!.x + 1;
  const y = box!.y + box!.height / 2;
  // Tap the picture until the controls are up and the bar is under the finger.
  await expect
    .poll(async () => {
      const onBar = await page.evaluate(
        ([x, y]) => document.elementFromPoint(x, y)?.tagName !== "VIDEO",
        [x, y]
      );
      if (!onBar) await page.touchscreen.tap(195, y - 60);
      return onBar;
    })
    .toBe(true);
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[x, y], ...rightwards(x, 200, y)]);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/watch\//);
});

test("a second finger cancels an edge swipe", async ({ page }) => {
  await openFirstVideo(page);
  const cdp = await page.context().newCDPSession(page);
  const touch = (
    type: "touchStart" | "touchMove" | "touchEnd",
    touchPoints: { x: number; y: number; id: number }[]
  ) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints });
  await touch("touchStart", [{ x: 4, y: 760, id: 1 }]);
  for (const [x, y] of rightwards(4, 150, 760)) {
    await touch("touchMove", [{ x, y, id: 1 }]);
  }
  // A tap with another finger while the first is held past the threshold.
  await touch("touchStart", [
    { x: 150, y: 760, id: 1 },
    { x: 300, y: 400, id: 2 },
  ]);
  await touch("touchEnd", [{ x: 150, y: 760, id: 1 }]);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/watch\//);
  await touch("touchEnd", []);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/watch\//);
});

test("the first page of the app has nothing to swipe back to", async ({
  page,
}) => {
  await launch(page, "/history");
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[4, 600], ...rightwards(4, 200, 600)]);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/history$/);
});

test("a swipe closes the dialog or sheet on top before it goes back", async ({
  page,
}) => {
  await openFirstVideo(page);
  const cdp = await page.context().newCDPSession(page);
  const swipe = () => drag(cdp, [[4, 760], ...rightwards(4, 200, 760)]);
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  await swipe();
  await expect(dialog).toHaveCount(0);

  const sheet = page.getByRole("dialog", { name: "Download" });
  // On the sheet, and on the dimmed page above it.
  for (const y of [760, 300]) {
    await page.locator("[data-horde='download-button']").click();
    await expect(sheet).toBeVisible();
    await drag(cdp, [[4, y], ...rightwards(4, 200, y)]);
    await expect(sheet).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\//);
  }

  await swipe();
  await expect(page).toHaveURL(/\/$/);
});

test("the Home tab goes to the top, also from under Ask", async ({ page }) => {
  await launch(page, "/");
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  const bar = page.locator("[data-horde='tab-bar']");
  const scrolled = () => page.evaluate(() => Math.round(window.scrollY));
  await page.evaluate(() => window.scrollTo(0, 900));
  await scrollUpABit(page);
  await bar.getByRole("button", { name: "Ask" }).click();
  await expect(page.locator("[data-horde='help-chat']")).toBeVisible();
  // The tab bar is away while the question box has the focus.
  await page.evaluate(() => (document.activeElement as HTMLElement).blur());
  await expect(bar).toBeInViewport({ ratio: 1 });
  expect(await scrolled()).toBeGreaterThan(500);
  await bar.getByRole("link", { name: "Home" }).click();
  await expect(page.locator("[data-horde='help-chat']")).toHaveCount(0);
  await expect.poll(scrolled).toBe(0);
  // It is not taken back down as Ask's history entry goes.
  await page.waitForTimeout(300);
  expect(await scrolled()).toBe(0);
});

test("a browser tab has no edge swipe", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "standalone", {
      get: () => false,
      configurable: true,
    });
  });
  await openFirstVideo(page);
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[4, 760], ...rightwards(4, 200, 760)]);
  await page.waitForTimeout(300);
  await expect(page).toHaveURL(/\/watch\//);
  await expect(page.getByRole("navigation", { name: "Tabs" })).toHaveCount(0);
});

test("the installed app on a phone has a floating tab bar", async ({
  page,
}) => {
  await launch(page, "/");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  // Home, Search, Download and Ask by default; only the current tab shows
  // its label, but every tab keeps it as its name (the Download badge adds a
  // count to its text).
  await expect(tabs.locator("a, button")).toHaveText([
    /Home/,
    /Search/,
    /Download/,
    /Ask/,
  ]);
  await expect(tabs.getByRole("link", { name: "Home" })).toHaveAttribute(
    "aria-current",
    "page"
  );
  await tabs.getByRole("link", { name: "Download" }).click();
  await expect(page).toHaveURL(/\/download$/);
  await expect(tabs.getByRole("link", { name: "Download" })).toHaveAttribute(
    "aria-current",
    "page"
  );
  await expect(tabs.getByRole("link", { name: "Home" })).not.toHaveAttribute(
    "aria-current"
  );

  // The current tab again scrolls back to the top.
  await expect
    .poll(() =>
      page.evaluate(() => {
        window.scrollTo(0, 400); // again until the page has loaded its length
        return window.scrollY;
      })
    )
    .toBe(400);
  await scrollUpABit(page);
  await tabs.getByRole("link", { name: "Download" }).click();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);

  // The page ends above the bar: its last line is not hidden behind it.
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  const footer = await page.getByRole("link", { name: "Docs" }).boundingBox();
  await scrollUpABit(page);
  const island = await tabs.locator(".ui-panel").boundingBox();
  expect(footer!.y + footer!.height).toBeLessThanOrEqual(island!.y);
  // A floating island: clear of the screen's sides and bottom.
  expect(island!.x).toBeGreaterThan(16);
  expect(island!.y + island!.height).toBeLessThan(844);
});

test("the page blurs more the lower it is behind the tab bar", async ({
  page,
}) => {
  await launch(page, "/");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  const band = tabs.locator(".gradient-blur");
  // Two masked layers, the stronger one toward the bottom, beside the
  // island (it slides away with the bar) and never around it.
  await expect(band.locator("> div")).toHaveCount(2);
  await expect(band.locator("> div").first()).toHaveCSS(
    "backdrop-filter",
    "blur(3px)"
  );
  await expect(band.locator("> div").last()).toHaveCSS(
    "backdrop-filter",
    "blur(12px)"
  );
  await expect(band.locator(".ui-glass-host")).toHaveCount(0);
  // From a little above the island to the bottom of the screen.
  const box = (await band.boundingBox())!;
  const island = (await tabs.locator(".ui-glass-host").boundingBox())!;
  expect(box.y).toBeLessThan(island.y - 8);
  expect(box.y + box.height).toBe(844);

  // It catches no taps: the tabs and the page beside the island get them.
  const hit = ([x, y]: number[]) =>
    page.evaluate(
      ([x, y]) => {
        const el = document.elementFromPoint(x, y);
        return el?.closest("a")?.textContent ?? el?.closest("nav")?.ariaLabel;
      },
      [x, y]
    );
  const home = (await tabs.getByRole("link", { name: "Home" }).boundingBox())!;
  expect(await hit([home.x + 10, home.y + home.height / 2])).toBe("Home");
  expect(await hit([4, box.y + 4])).not.toBe("Tabs");

  // Off where the system asks for less transparency.
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setEmulatedMedia", {
    features: [{ name: "prefers-reduced-transparency", value: "reduce" }],
  });
  await expect(band).toBeHidden();
});

test("with panels made opaque, nothing blurs behind the tab bar", async ({
  page,
}) => {
  const transparency = async (strength: number) => {
    const res = await page.request.patch("/api/settings", {
      headers: CSRF_HEADERS,
      data: { ui: { translucent_panel_strength: strength } },
    });
    expect(res.ok()).toBeTruthy();
  };
  await transparency(0);
  try {
    await launch(page, "/");
    const tabs = page.getByRole("navigation", { name: "Tabs" });
    await expect(tabs.getByRole("link", { name: "Home" })).toBeVisible();
    // Not hidden: not there, so its blur layers cost nothing.
    await expect(tabs.locator(".gradient-blur")).toHaveCount(0);
  } finally {
    await transparency(0.5);
  }
});

test("the Download tab rings the progress of running downloads", async ({
  page,
}) => {
  const id = await queuedJobId(page);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await launch(page, "/");
  const tab = page
    .getByRole("navigation", { name: "Tabs" })
    .getByRole("link", { name: /Download/ });
  const ring = tab.locator("[data-current-value]");
  await expect(tab).toContainText("1");
  await expect(ring).toHaveCount(0);

  frames = [
    {
      job_id: id,
      status: "downloading",
      progress: 40,
      downloaded_bytes: 400,
      total_bytes: 1000,
    },
  ];
  await expect(ring).toHaveAttribute("data-current-value", "40");
  // Post-processing: the download itself is done.
  frames = [{ job_id: id, status: "processing", stage: "merging" }];
  await expect(ring).toHaveAttribute("data-current-value", "100");
});

test("the Search tab opens the search box and Ask opens the chat", async ({
  page,
}) => {
  await launch(page, "/history");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  await tabs.getByRole("button", { name: "Search" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("searchbox", { name: "Search library" })
  ).toBeFocused();
  await page.getByRole("button", { name: "Close search" }).click();

  await tabs.getByRole("button", { name: "Ask", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Ask", exact: true });
  await expect(panel).toBeVisible();
  // Its question box takes focus, so the island steps aside for the keyboard
  // and the panel drops to the bottom of the screen.
  await expect(tabs).toHaveClass(/translate-y-full/);
  // Once the keyboard is closed the panel sits above the island, so Ask is
  // there to close it.
  await page.evaluate(() => (document.activeElement as HTMLElement).blur());
  await expect(tabs).not.toHaveClass(/translate-y-full/);
  const panelBox = await panel.boundingBox();
  const island = await tabs.locator(".ui-panel").boundingBox();
  expect(panelBox!.y + panelBox!.height).toBeLessThanOrEqual(island!.y);
  await tabs.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(panel).toHaveCount(0);
});

test("a tap in Ask while typing lands where it was aimed", async ({ page }) => {
  const answer = "Here is how.";
  // An AI answer: the e2e server has no provider, so say there is one.
  await page.route(/\/api\/ai\/help\/info$/, (route) =>
    route.fulfill({
      json: {
        model: null,
        tier: "medium",
        provider_label: "a test provider",
        local: true,
        available: true,
      },
    })
  );
  await page.route(/\/api\/ask\/chat$/, (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: [
        { type: "token", text: answer },
        {
          type: "done",
          message: { id: null, role: "assistant", content: answer },
        },
      ]
        .map((e) => `data: ${JSON.stringify(e)}\n\n`)
        .join(""),
    })
  );
  await launch(page, "/");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  await tabs.getByRole("button", { name: "Ask", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Ask", exact: true });
  await panel.getByRole("textbox", { name: "Your question" }).fill("how?");
  // The tap takes focus from the question box. The island must not come
  // back (lifting the panel) under the finger before the tap is done.
  await panel.getByRole("button", { name: "Send" }).tap();
  await expect(panel.getByText(answer)).toBeVisible();
});

test("Settings chooses the tabs and their order", async ({ page }) => {
  await launch(page, "/settings?tab=appearance");
  const shown = page.getByRole("list", { name: "Tabs shown" });
  await shown.getByRole("button", { name: "Remove Ask" }).click();
  await page.getByRole("button", { name: "Add History" }).click();
  const earlier = shown.getByRole("button", { name: "Move History earlier" });
  await earlier.click();
  // Focus stays on the control that was used, in the tab's new row.
  await expect(earlier).toBeFocused();
  await expect(shown.getByRole("listitem")).toHaveText([
    "Home",
    "Search",
    "History",
    "Download",
  ]);
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  await expect(tabs.locator("a, button")).toHaveText([
    /Home/,
    /Search/,
    /History/,
    /Download/,
  ]);
  // Wait for the reset to reach the server: the preference is synced.
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/settings") && r.request().method() === "PATCH"
  );
  await page.getByRole("button", { name: "Reset" }).click();
  await saved;
  await expect(tabs.locator("a, button")).toHaveText([
    /Home/,
    /Search/,
    /Download/,
    /Ask/,
  ]);
});

test("Liquid glass turns the floating bars into glass that bends", async ({
  page,
}) => {
  await launch(page, "/settings?tab=appearance");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  const island = tabs.locator(".ui-glass-host");
  await expect(page.locator(".liquid-glass")).toHaveCount(0);
  await page.getByRole("switch", { name: /Liquid glass/ }).click();
  const glass = island.locator(".liquid-glass");
  // Chromium bends the backdrop through the bar's own displacement map; the
  // bar gives up its own fill to the glass layer behind its tabs.
  await expect(glass).toHaveAttribute("data-refract", "");
  await expect(glass).toHaveCSS("backdrop-filter", /^url\("#liquid-glass-/);
  await expect(island).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  // The top bar too, as the darker glass that text sits on.
  await expect(
    page.locator("header[data-horde='nav'] > .liquid-glass-legible")
  ).toHaveAttribute("data-refract", "");
  const filterId = await glass.locator("filter").getAttribute("id");
  // A wider bar (another tab's label open) gets a map of its own size.
  await scrollUpABit(page);
  await tabs.getByRole("link", { name: "Download" }).click();
  await expect(glass.locator("filter")).not.toHaveId(filterId!);
  await expect(tabs.locator("a, button")).toHaveText([
    /Home/,
    /Search/,
    /Download/,
    /Ask/,
  ]);
});

test("Liquid glass is frosted where the backdrop cannot bend", async ({
  page,
}) => {
  // Safari, every iPhone browser and Firefox: no userAgentData.
  await page.addInitScript(() => {
    delete (Navigator.prototype as { userAgentData?: unknown }).userAgentData;
  });
  await launch(page, "/settings?tab=appearance");
  await page.getByRole("switch", { name: /Liquid glass/ }).click();
  const glass = page
    .getByRole("navigation", { name: "Tabs" })
    .locator(".liquid-glass");
  await expect(glass).toHaveCSS("backdrop-filter", /^blur\(/);
  await expect(glass).not.toHaveAttribute("data-refract");
  await expect(glass.locator("filter")).toHaveCount(0);
});

test("the tab bar steps aside for the keyboard", async ({ page }) => {
  await launch(page, "/");
  const tabs = page.getByRole("navigation", { name: "Tabs" });
  await expect(tabs).not.toHaveClass(/translate-y-full/);
  await page
    .locator("header")
    .getByRole("button", { name: "Search", exact: true })
    .click();
  await expect(
    page.getByRole("searchbox", { name: "Search library" })
  ).toBeFocused();
  await expect(tabs).toHaveClass(/translate-y-full/);
  await page.getByRole("button", { name: "Close search" }).click();
  await expect(tabs).not.toHaveClass(/translate-y-full/);
});

/**
 * Stand in for iOS's keyboard: the visual viewport shrinks to `height` and is
 * panned `top` px down the page, while fixed boxes stay where they were.
 */
async function fakeKeyboard(page: Page, top: number, height: number) {
  await page.evaluate(
    ([top, height]) => {
      const vv = new EventTarget();
      Object.defineProperties(vv, {
        offsetTop: { value: top },
        height: { value: height },
        scale: { value: 1 },
      });
      Object.defineProperty(window, "visualViewport", {
        value: vv,
        configurable: true,
      });
    },
    [top, height]
  );
}

async function showKeyboard(page: Page) {
  await page.evaluate(() =>
    window.visualViewport!.dispatchEvent(new Event("resize"))
  );
}

test("Ask stays above the keyboard, header and all", async ({ page }) => {
  await launch(page, "/");
  await fakeKeyboard(page, 200, 420);
  await page
    .getByRole("navigation", { name: "Tabs" })
    .getByRole("button", { name: "Ask", exact: true })
    .click();
  const panel = page.getByRole("dialog", { name: "Ask", exact: true });
  await expect(panel).toBeVisible();
  await showKeyboard(page);
  await expect
    .poll(async () => (await panel.boundingBox())!.y)
    .toBeGreaterThanOrEqual(200);
  const box = (await panel.boundingBox())!;
  expect(box.y + box.height).toBeLessThanOrEqual(620);
  await expect(panel.getByRole("textbox")).toBeInViewport();
});

test("the nav follows the keyboard when Search opens it from far down", async ({
  page,
}) => {
  await launch(page, "/");
  const header = page.locator("header");
  await expect
    .poll(() =>
      page.evaluate(() => {
        window.scrollTo(0, window.scrollY + 300);
        return window.scrollY;
      })
    )
    .toBeGreaterThan(600);
  await expect(header).toHaveAttribute("data-nav-hidden", "true");

  await scrollUpABit(page);
  await fakeKeyboard(page, 300, 420);
  await page
    .getByRole("navigation", { name: "Tabs" })
    .getByRole("button", { name: "Search" })
    .click();
  await expect(
    page.getByRole("searchbox", { name: "Search library" })
  ).toBeFocused();
  await showKeyboard(page);
  await expect(header).not.toHaveAttribute("data-nav-hidden");
  await expect.poll(async () => (await header.boundingBox())!.y).toBe(300);
});

test("pulling a page down from its top reloads it", async ({ page }) => {
  await openFirstVideo(page);
  await mark(page);
  const cdp = await page.context().newCDPSession(page);
  const reloaded = page.waitForEvent("load");
  // Start below the player, on the page itself.
  await drag(cdp, [[195, 560], ...downwards(195, 560, 760)]);
  await reloaded;
  expect(await kept(page)).toBe(false);
  await expect(page).toHaveURL(/\/watch\//);
});

test("a short pull, or one on a scrolled page, does not refresh", async ({
  page,
}) => {
  await launch(page, "/");
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
  await mark(page);
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[195, 400], ...downwards(195, 400, 460)]);
  await expect(page.locator("[data-horde='pull-to-refresh']")).toHaveCount(0);
  await page.evaluate(() => window.scrollTo(0, 400));
  await drag(cdp, [[195, 300], ...downwards(195, 300, 600)]);
  await page.waitForTimeout(500);
  expect(await kept(page)).toBe(true);
});

test("pulling Recommended down reshuffles it instead of reloading", async ({
  page,
}) => {
  await launch(page, "/");
  await page.getByRole("tab", { name: "Recommended" }).click();
  await expect(page.locator("[data-rec-key]").first()).toBeVisible();
  await mark(page);
  const refreshed = page.waitForRequest(
    (r) => r.url().endsWith("/api/discover/refresh") && r.method() === "POST"
  );
  const cdp = await page.context().newCDPSession(page);
  await drag(cdp, [[195, 300], ...downwards(195, 300, 520)]);
  await refreshed;
  expect(await kept(page)).toBe(true);
});

const navBars = (page: Page) => ({
  top: page.locator("[data-horde='nav']"),
  tabs: page.locator("[data-horde='tab-bar']"),
});

test("the tab bar and the header leave on scrolling down and return on scrolling up", async ({
  page,
}) => {
  await launch(page, "/download");
  const { top, tabs } = navBars(page);
  await expect(tabs).toBeInViewport();
  await expect
    .poll(() =>
      page.evaluate(() => {
        window.scrollTo(0, 150); // again until the page has loaded its length
        return window.scrollY;
      })
    )
    .toBe(150);
  await expect(tabs).not.toBeInViewport();
  await expect(top).not.toBeInViewport();
  await page.evaluate(() => window.scrollTo(0, 100));
  await expect(tabs).toBeInViewport({ ratio: 1 });
  await expect(top).toBeInViewport({ ratio: 1 });
});

test("turning the phone back brings the bars back on a page too short to scroll", async ({
  page,
}) => {
  // A page moved by the turn itself is not always reported (iPhone), so the
  // bars cannot count on a scroll event to come back.
  await page.addInitScript(() =>
    window.addEventListener(
      "scroll",
      (e) => {
        if ((window as Window & { mute?: boolean }).mute)
          e.stopImmediatePropagation();
      },
      true
    )
  );
  await launch(page, "/playlists");
  const { top, tabs } = navBars(page);
  const cdp = await page.context().newCDPSession(page);
  const turn = (width: number, height: number) =>
    cdp.send("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: true,
    });
  await turn(844, 390);
  await page.waitForTimeout(600);
  await page.evaluate(() => window.scrollTo(0, 60));
  await expect(top).toHaveAttribute("data-nav-hidden", "true");
  await page.evaluate(() => {
    (window as Window & { mute?: boolean }).mute = true;
  });
  await turn(390, 844);
  await expect(top).not.toHaveAttribute("data-nav-hidden");
  await expect(top).toBeInViewport({ ratio: 1 });
  await expect(tabs).toBeInViewport({ ratio: 1 });
  await tabs.getByRole("link", { name: "Home" }).tap();
  await expect(page).toHaveURL(/\/$/);
});

test("Ask is not offered while offline", async ({ page }) => {
  await launch(page, "/");
  const { tabs } = navBars(page);
  await expect(tabs.getByRole("button", { name: "Ask" })).toBeVisible();
  await page.evaluate(() => localStorage.setItem("horde:offlineMode", "1"));
  await page.reload();
  await expect(page.locator("[data-horde='offline-page']")).toBeVisible();
  await expect(tabs.getByRole("link", { name: "Home" })).toBeVisible();
  await expect(tabs.getByRole("button", { name: "Ask" })).toHaveCount(0);
  await expect(page.locator("[data-horde='nav-ask']")).toHaveCount(0);
});

test.describe("captions in the iPhone's own fullscreen player", () => {
  // The caption file is answered here, not by the worker.
  test.use({ serviceWorkers: "block" });

  test("are centred, where YouTube's file asks for the left edge", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      // An iPhone has no element fullscreen, only the video's own player.
      for (const name of ["requestFullscreen", "webkitRequestFullscreen"])
        Object.defineProperty(Element.prototype, name, { value: undefined });
      Object.assign(HTMLVideoElement.prototype, {
        webkitEnterFullscreen(this: HTMLVideoElement) {
          this.dispatchEvent(new Event("webkitbeginfullscreen"));
        },
      });
    });
    await page.route(/\/api\/videos\/\d+\/subtitles\/en/, (route) =>
      route.fulfill({
        contentType: "text/vtt",
        body: "WEBVTT\n\n00:00:00.000 --> 00:00:59.000 align:start position:0%\nHello there\n",
      })
    );
    await page.route(/\/api\/videos\/\d+$/, async (route) => {
      const video = await (await route.fetch()).json();
      await route.fulfill({
        json: { ...video, subtitles: [{ lang: "en", path: "x.en.vtt" }] },
      });
    });
    await openFirstVideo(page);
    const video = page.locator("video").first();
    await video.evaluate((v: HTMLVideoElement) => v.pause());
    const cc = page.getByRole("button", { name: "CC (subtitles)" });
    await cc.tap();
    await expect(cc).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".subtitle-overlay")).toContainText(
      "Hello there"
    );
    await page.getByRole("button", { name: "Fullscreen", exact: true }).tap();
    await expect
      .poll(() =>
        video.evaluate((v: HTMLVideoElement) => {
          const [track] = v.textTracks;
          const cue = track?.cues?.[0] as VTTCue | undefined;
          return [track?.mode, cue?.align, cue?.position];
        })
      )
      .toEqual(["showing", "center", "auto"]);
  });
});
