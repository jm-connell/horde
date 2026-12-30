import type { Locator, Page } from "@playwright/test";
import { ACCOUNTS } from "./accounts";
import {
  anonymousContext,
  expect,
  hasDesktopPlayerChrome,
  morphDone,
  onPhone,
  openNav,
  signInWithForm,
  test,
  videoCard,
} from "./fixtures";

test("watch page shows metadata, chapters, and player controls", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  // The header's channel link; related videos below link their channels too.
  const channel = page
    .locator("a:not([data-horde='related-item'] a)")
    .filter({ hasText: /^Northwind$/ });
  await expect(channel).toBeVisible();
  // Posted May 14, 2024: relative time beside the channel, the date on hover.
  await expect(
    channel.locator("xpath=..").locator('[title="May 14, 2024"]')
  ).toHaveText(/^\d+y ago$/);
  await expect(page.getByText("Aurora over the ridge line.")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "0:00 Cold open" })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "0:42 Main theme" })
  ).toBeVisible();
  // Chromium may autoplay the seeded file, so the transport starts on Pause.
  await page.locator("video").first().hover();
  const pause = page.getByRole("button", { name: "Pause", exact: true });
  const play = page.getByRole("button", { name: "Play", exact: true });
  await expect(pause.or(play)).toBeVisible();
  if (await pause.isVisible()) await pause.click();
  await expect(play).toBeVisible();
  // "Main theme" starts at 0:42 in a 20 s file: once the duration is known,
  // the seek bar has no (invisible, focusable) marker for it.
  await expect
    .poll(() =>
      page
        .locator("video")
        .first()
        .evaluate((v) => (v as HTMLVideoElement).duration)
    )
    .toBeGreaterThan(0);
  await expect(
    page.getByRole("button", { name: /^Chapter Main theme at/ })
  ).toHaveCount(0);
  if (hasDesktopPlayerChrome(page)) {
    await expect(
      page.getByRole("button", { name: "Mute", exact: true })
    ).toBeVisible();
  }
  await expect(page.getByTitle("Playback speed")).toHaveText("1x");

  if (hasDesktopPlayerChrome(page)) {
    await page.getByRole("button", { name: "Theater", exact: true }).click();
    const theater = page.getByRole("button", { name: "Theater", exact: true });
    await expect(theater).toHaveAttribute("aria-pressed", "true");
    await expect(theater).not.toHaveClass(/text-gray-200/);
  }

  await page.getByTitle("Playback speed").click();
  await page.getByRole("button", { name: "1.5x", exact: true }).click();
  await expect(page.getByTitle("Playback speed")).toHaveText("1.5x");

  if (hasDesktopPlayerChrome(page)) {
    await page.getByRole("button", { name: "Mute", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "Unmute", exact: true })
    ).toBeVisible();
  }

  await channel.click();
  await expect(
    page.getByRole("heading", { name: "Northwind", level: 1 })
  ).toBeVisible();
});

/** Record what each view transition animates, read as it starts. */
async function recordMorphs(page: Page) {
  await page.addInitScript(() => {
    const w = window as unknown as { __morphs: string[][] };
    w.__morphs = [];
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = ((update) => {
      const transition = start(update);
      void transition.ready.then(
        () =>
          w.__morphs.push(
            document
              .getAnimations()
              .map((a) => (a.effect as KeyframeEffect).pseudoElement ?? "")
          ),
        () => w.__morphs.push(["skipped"])
      );
      return transition;
    }) as typeof document.startViewTransition;
  });
  return () =>
    page.evaluate(
      () => (window as unknown as { __morphs: string[][] }).__morphs
    );
}

/**
 * Open a card the way a mouse usually does on a LAN: the button goes down,
 * the video's details arrive (the press starts loading them), then it comes
 * up. Playwright's own click is too quick for that.
 */
async function pressOpen(page: Page, card: Locator) {
  const id = /^\/watch\/(\d+)$/.exec((await card.getAttribute("href")) ?? "");
  expect(id).not.toBeNull();
  await card.locator("[data-preview-frame]").hover();
  const loaded = page.waitForResponse(
    (r) =>
      new URL(r.url()).pathname === `/api/videos/${id![1]}` &&
      r.request().method() === "GET"
  );
  await page.mouse.down();
  await (await loaded).finished();
  // The answer is here; give the page two frames to take it in, or the click
  // finds no details and opens the video without the morph.
  await page.evaluate(
    () =>
      new Promise((done) =>
        requestAnimationFrame(() => requestAnimationFrame(done))
      )
  );
  await page.mouse.up();
}

test("a card's thumbnail grows into the player, also over a playing video", async ({
  page,
}) => {
  const morphs = await recordMorphs(page);
  // Every name is gone once a transition ends (the root's is the browser's).
  const namesLeft = () =>
    page.evaluate(() =>
      [...document.querySelectorAll("body *")]
        .filter((el) => getComputedStyle(el).viewTransitionName !== "none")
        .map((el) => el.outerHTML.slice(0, 80))
    );
  // The card is always captured; the player joins when it is laid out within
  // the wait (300ms, too close to time here), so check the key it is found by.
  const fromCard = "::view-transition-old(horde-watch-player)";
  const playerKeyIsUrlId = async () => {
    const id = /\/watch\/(\d+)$/.exec(page.url())?.[1];
    await expect(page.locator("[data-watch-player]")).toHaveAttribute(
      "data-watch-player",
      id ?? "missing"
    );
  };

  await page.goto("/");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  // The first open after a page load keeps the library up while the watch
  // page's code loads: the route's "Loading" fallback would stand in the
  // player's place for at least 300ms, past the wait.
  await page.evaluate(() => {
    const w = window as unknown as { __fallbackShown: boolean };
    w.__fallbackShown = false;
    new MutationObserver(() => {
      w.__fallbackShown ||= [
        ...document.querySelectorAll("main [role='status']"),
      ].some((el) => el.textContent?.trim() === "Loading");
    }).observe(document.body, { childList: true, subtree: true });
  });
  await pressOpen(page, videoCard(page, "Aurora Drift").first());
  await expect(page).toHaveURL(/\/watch\/\d+$/);
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  await expect.poll(morphs).toHaveLength(1);
  expect((await morphs())[0]).toContain(fromCard);
  await playerKeyIsUrlId();
  expect(
    await page.evaluate(
      () => (window as unknown as { __fallbackShown: boolean }).__fallbackShown
    )
  ).toBe(false);
  await expect.poll(namesLeft).toEqual([]);
  await expect(page.locator("html")).not.toHaveAttribute("data-watch-morph");

  // Back to the library with the video playing in the mini player.
  await page
    .locator("video")
    .first()
    .evaluate((v: HTMLVideoElement) => v.play());
  await page.goBack();
  await expect(page.locator(".player-mini")).toBeVisible();
  await expect(
    videoCard(page, "Aurora Drift").last().locator("[data-preview-frame]")
  ).toHaveCSS("view-transition-name", "none");

  // Another video opens over it: the card grows into the player.
  await pressOpen(page, videoCard(page, "Kiln fire"));
  await expect(
    page.getByRole("heading", { name: "Kiln fire", level: 1 })
  ).toBeVisible();
  await expect(page.locator(".player-mini")).toHaveCount(0);
  await expect.poll(morphs).toHaveLength(2);
  expect((await morphs())[1]).toContain(fromCard);
  await playerKeyIsUrlId();
  await expect.poll(namesLeft).toEqual([]);

  // Under reduced motion it is a plain navigation, however slow the press
  // (which then loads nothing ahead).
  await page.goBack();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await videoCard(page, "Paper Kites").click({ delay: 500 });
  await expect(
    page.getByRole("heading", { name: "Paper Kites", level: 1 })
  ).toBeVisible();
  expect(await morphs()).toHaveLength(2);
});

test("a card whose details are still loading opens at once, without the morph", async ({
  page,
}) => {
  const morphs = await recordMorphs(page);
  await page.goto("/");
  const card = videoCard(page, "Kiln fire");
  await expect(card).toBeVisible();
  // A slow server: the details arrive long after the click.
  await page.route(/\/api\/videos\/\d+$/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 1500));
    await route.continue();
  });
  await card.click();
  await expect(page).toHaveURL(/\/watch\/\d+$/);
  await expect(
    page.getByRole("heading", { name: "Kiln fire", level: 1 })
  ).toBeVisible();
  // Nothing held the old page up waiting for them.
  expect(await morphs()).toEqual([]);
});

test("a press while a card grows into the player ends the growing", async ({
  page,
}) => {
  await page.goto("/");
  // Long enough that only the press can end it within the test's wait.
  await page.addStyleTag({
    content:
      "html[data-watch-morph]::view-transition-group(*) { animation-duration: 20s !important; }",
  });
  const html = page.locator("html");
  await pressOpen(page, videoCard(page, "Aurora Drift").first());
  await expect(html).toHaveAttribute("data-watch-morph", "");
  await page.mouse.click(10, 300);
  await expect(html).not.toHaveAttribute("data-watch-morph", {
    timeout: 3000,
  });
});

test("watch page can add the video to a playlist", async ({ page }) => {
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  if (await onPhone(page)) {
    await page.getByTitle("More actions").click();
    await page.getByRole("menuitem", { name: "Add to playlist" }).click();
  } else await page.getByRole("button", { name: "+ Playlist" }).click();
  await page.getByRole("button", { name: "Evening set" }).click();
  await expect(page.getByText("Added to Evening set")).toBeVisible();

  await page.goto("/playlists");
  await page.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(page.getByRole("link", { name: /Kiln fire/ })).toBeVisible();
});

test("more actions opens edit details", async ({ page }) => {
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: "Edit details" }).click();
  await expect(
    page.getByRole("button", { name: "Save changes" })
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("button", { name: "Save changes" })).toHaveCount(
    0
  );
  await expect(page.getByTitle("More actions")).toBeVisible();
});

test("copy link gives an address that opens the video after signing in", async ({
  page,
  context,
  browser,
  baseURL,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: "Copy link" }).click();
  await expect(page.getByText("Link copied")).toBeVisible();
  const link = await page.evaluate(() => navigator.clipboard.readText());
  expect(link).toBe(baseURL + new URL(page.url()).pathname);

  const friend = await anonymousContext(browser, baseURL);
  const theirs = await friend.newPage();
  await theirs.goto(link);
  const { username, password } = ACCOUNTS.member;
  await signInWithForm(theirs, username, password);
  await expect(
    theirs.getByRole("heading", { name: "Kiln fire", level: 1 })
  ).toBeVisible();
  expect(theirs.url()).toBe(link);
  await friend.close();
});

test("without a clipboard, copy link shows the address to copy by hand", async ({
  page,
}) => {
  // As over plain http, where a browser has none.
  await page.addInitScript(() =>
    Object.defineProperty(navigator, "clipboard", { value: undefined })
  );
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: "Copy link" }).click();
  await expect(page.getByRole("alert")).toContainText(page.url());
});

test("more actions stays inside the window", async ({ page }) => {
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  await page.getByTitle("More actions").click();
  const menu = page.getByRole("menu", { name: "Video actions" });
  await expect(
    menu.getByRole("menuitem", { name: "Edit details" })
  ).toBeVisible();
  // On a phone the trigger sits near the right edge; the menu must not run off it.
  const box = await menu.boundingBox();
  const width = page.viewportSize()!.width;
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(width);
});

test("an open menu stays with its button when the page grows above it", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Harbor Lights").first().click();
  const trigger = page.getByTitle("More actions");
  await expect(trigger).toBeVisible();
  // While the page loads the player is small and the menu opens downward.
  const player = await page.addStyleTag({
    content: "video { height: 60px !important }",
  });
  await trigger.click();
  const menu = page.getByRole("menu", { name: "Video actions" });
  await expect(menu.getByRole("menuitem", { name: "Delete" })).toBeVisible();
  const button = (await trigger.boundingBox())!;
  expect((await menu.boundingBox())!.y).toBeGreaterThan(button.y);

  // Then the player gets its size and pushes the button to 40px above the
  // window's bottom edge, with nothing scrolled.
  const below = page.viewportSize()!.height - (button.y + button.height);
  await player.evaluate(
    (style, height) => {
      style.textContent = `video { height: ${height}px !important }`;
    },
    60 + below - 40
  );

  await expect(async () => {
    const at = (await menu.boundingBox())!;
    const above = (await trigger.boundingBox())!.y - (at.y + at.height);
    expect(at.y).toBeGreaterThanOrEqual(0);
    expect(above).toBeGreaterThanOrEqual(0);
    expect(above).toBeLessThan(10);
  }).toPass({ timeout: 5_000 });
});

test("a slow response for the previous video does not replace the current one", async ({
  page,
  request,
}) => {
  const { items: videos }: { items: { id: number; title: string }[] } = await (
    await request.get("/api/videos")
  ).json();
  const slow = videos.find((v) => v.title === "Aurora Drift")!;
  const current = videos.find((v) => v.title === "Harbor Lights")!;

  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route(new RegExp(`/api/videos/${slow.id}$`), async (route) => {
    await gate;
    await route.continue();
  });

  const slowRequested = page.waitForRequest(
    (req) => new URL(req.url()).pathname === `/api/videos/${slow.id}`
  );
  await page.goto(`/watch/${slow.id}`);
  await slowRequested;
  // Client-side navigation to another video while the first fetch is pending.
  await page.evaluate((id) => {
    window.history.pushState({}, "", `/watch/${id}`);
    window.dispatchEvent(new PopStateEvent("popstate"));
  }, current.id);
  await expect(
    page.getByRole("heading", { name: current.title, level: 1 })
  ).toBeVisible();

  release();
  // Give the stale response time to land; the page must keep showing the
  // video that is actually being watched.
  await page.waitForTimeout(500);
  await expect(
    page.getByRole("heading", { name: current.title, level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: slow.title, level: 1 })
  ).toHaveCount(0);
});

test("theater mode keeps the nav brand off the window edge", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "theater is desktop only");
  // Tall enough that the video fills the width, so its frame inset is 0.
  await page.setViewportSize({ width: 1000, height: 1000 });
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await page.locator("video").first().hover();
  await page.getByRole("button", { name: "Theater", exact: true }).click();
  const row = page.locator('[data-horde="nav"] > div').first();
  await expect(row).toHaveCSS("padding-left", "24px");
  await expect(row).toHaveCSS("padding-right", "24px");
});

test("the top bar follows a 4:3 picture in theater only where it fits", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "theater is desktop only");
  await page.addInitScript(() => {
    for (const [name, value] of [
      ["videoWidth", 640],
      ["videoHeight", 480],
    ] as const)
      Object.defineProperty(HTMLVideoElement.prototype, name, {
        get: () => value,
      });
  });
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await page.locator("video").first().hover();
  await page.getByRole("button", { name: "Theater", exact: true }).click();
  const nav = page.locator('[data-horde="nav"]');
  const row = nav.locator("> div").first();
  const box = async (name: RegExp, role: "link" | "button") =>
    (await nav.getByRole(role, { name }).boundingBox())!;

  // The picture is 1224px wide here, and the bar lines up with it.
  await expect(row).toHaveCSS("padding-left", "348px");
  // Here it is 1020px: less than the links and buttons need.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(async () => {
    const settings = await box(/^Settings/, "link");
    const ask = await box(/^Ask$/, "button");
    expect(settings.x + settings.width).toBeLessThanOrEqual(ask.x);
  }).toPass({ timeout: 15_000 });
  await expect(row).toHaveCSS("padding-left", "24px");
});

test("ambient light glows around the theater player only when it is on", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "theater is desktop only");
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  const watchUrl = page.url();
  await page.locator("video").first().hover();
  await page.getByRole("button", { name: "Theater", exact: true }).click();
  const light = page.locator("[data-horde='ambient-light']");
  // Off by default, even once there is a frame to light the page with.
  await expect
    .poll(() =>
      page
        .locator("video")
        .first()
        .evaluate((v) => (v as HTMLVideoElement).readyState)
    )
    .toBeGreaterThanOrEqual(2);
  await expect(light).toHaveCount(0);

  await page.goto("/settings?tab=playback");
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/settings") && r.request().method() === "PATCH"
  );
  await page.getByRole("switch", { name: /Ambient light/ }).click();
  await saved;
  await page.goto(watchUrl);
  // Theater stuck; the light is lit with the picture's colors (the seeded
  // clip is a dark blue).
  await expect(light).toHaveAttribute("data-lit", "");
  const sampled = () =>
    light.evaluate((root) =>
      Array.from(root.querySelectorAll("canvas")).some((c) => {
        const px = c.getContext("2d")?.getImageData(8, 4, 1, 1).data;
        return px != null && px[3] === 255 && px[2] > px[0];
      })
    );
  await expect.poll(sampled).toBe(true);
  // It reaches past the player, under the page's text.
  const lightBox = await light.boundingBox();
  const playerBox = await page.locator("video").first().boundingBox();
  expect(lightBox).not.toBeNull();
  expect(playerBox).not.toBeNull();
  expect(lightBox!.y + lightBox!.height).toBeGreaterThan(
    playerBox!.y + playerBox!.height
  );
  await expect(light).toHaveCSS("z-index", "-10");

  // Expanded from the mini player, the video moves into the page already
  // loaded (no media event says so) and lights it all the same.
  await openNav(page, "Home");
  const mini = page.locator(".player-mini");
  await expect(mini).toBeVisible();
  await expect(light).toHaveCount(0);
  await mini.hover();
  await mini.getByRole("button", { name: "Expand" }).click();
  await expect(page).toHaveURL(/\/watch\//);
  await expect(light).toHaveAttribute("data-lit", "");
  await expect.poll(sampled).toBe(true);

  // The standard view has no light.
  await page.locator("video").first().hover();
  await page.getByRole("button", { name: "Theater", exact: true }).click();
  await expect(light).toHaveCount(0);
});

test("the player stays just under the nav when the safe-area inset changes", async ({
  page,
}) => {
  // iOS changes env(safe-area-inset-top) after load (PWA launch, rotation,
  // leaving fullscreen); the space under the fixed nav must follow it.
  const cdp = await page.context().newCDPSession(page);
  const setInset = (top: number) =>
    cdp.send("Emulation.setSafeAreaInsetsOverride", {
      insets: { top, topMax: top },
    });
  await setInset(59);
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  const video = page.locator("video").first();
  await expect(video).toBeVisible();
  const gap = () =>
    page.evaluate(() => {
      const nav = document.querySelector("[data-horde='nav']");
      const v = document.querySelector("video");
      if (!nav || !v) return NaN;
      return Math.round(
        v.getBoundingClientRect().top - nav.getBoundingClientRect().bottom
      );
    });
  // The page's own top padding.
  const expected = 24;
  await expect.poll(gap).toBe(expected);
  for (const top of [0, 118, 59]) {
    await setInset(top);
    await expect.poll(gap).toBe(expected);
  }
});

test("the description box keeps a readable width on a wide window", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "theater is desktop only");
  await page.setViewportSize({ width: 2400, height: 1300 });
  await page.goto("/");
  await videoCard(page, "Harbor Lights").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  const box = page
    .locator(".ui-panel")
    .filter({ has: page.getByText("Boats at dusk.") })
    .last();
  const width = async () => (await box.boundingBox())?.width ?? 0;

  // Standard mode with the related sidebar: the column is already bounded, so
  // the box spans it as before.
  await expect(page.locator("aside").filter({ visible: true })).toHaveCount(1);
  await expect.poll(width).toBeGreaterThan(1100);

  // Theater drops the sidebar: the box keeps a readable width, centred under
  // the full-bleed player rather than hugging the left edge.
  await page.locator("video").first().hover();
  await page.getByRole("button", { name: "Theater", exact: true }).click();
  await expect.poll(width).toBeLessThanOrEqual(1152);
  const offCentre = async () => {
    const b = await box.boundingBox();
    if (!b) return Infinity;
    return Math.abs(b.x - (2400 - (b.x + b.width)));
  };
  await expect.poll(offCentre).toBeLessThan(4);
});

test("dragged description and chapter sizes stick on this device", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "resizing is desktop only");
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await morphDone(page);
  const description = page
    .locator(".ui-panel")
    .filter({ has: page.getByText("Aurora over the ridge line.") })
    .last();
  const width = async () => (await description.boundingBox())?.width ?? 0;
  await expect.poll(width).toBeGreaterThan(0);
  const before = await width();

  const split = page.getByRole("separator", {
    name: "Resize description and chapters",
  });
  const handle = await split.boundingBox();
  if (!handle) throw new Error("split handle is not laid out");
  const x = handle.x + handle.width / 2;
  const y = handle.y + handle.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x - 120, y, { steps: 5 });
  await page.mouse.up();
  await expect.poll(width).toBeLessThan(before - 100);

  // Saved per device: a reload keeps the split.
  await page.reload();
  await expect.poll(width).toBeLessThan(before - 100);

  // Double-click puts the default back.
  await split.dblclick();
  await expect
    .poll(async () => Math.abs((await width()) - before))
    .toBeLessThan(2);
});

test("dragging the description open all the way expands it", async ({
  page,
}) => {
  test.skip(!hasDesktopPlayerChrome(page), "resizing is desktop only");
  await page.setViewportSize({ width: 1600, height: 1000 });
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await morphDone(page);
  const description = page
    .locator(".ui-panel")
    .filter({ has: page.getByText("Aurora over the ridge line.") })
    .last();
  await expect(description).toBeVisible();
  const height = async () => (await description.boundingBox())?.height ?? 0;
  const before = await height();

  const handle = await description
    .getByRole("separator", { name: "Resize description" })
    .boundingBox();
  if (!handle) throw new Error("resize handle is not laid out");
  const x = handle.x + handle.width / 2;
  const y = handle.y + handle.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y + 600, { steps: 8 });
  await page.mouse.up();

  // All the text is showing, so it counts as expanded: the arrow flips and
  // the tags button an expanded box has appears.
  await expect(
    description.getByRole("button", { name: "Collapse description" }).first()
  ).toBeVisible();
  await expect(
    description.getByRole("button", { name: /^Show (tags|notes)$/ })
  ).toBeVisible();

  // Collapsing goes back to the default size, not the dragged one.
  await description
    .getByRole("button", { name: "Collapse description" })
    .first()
    .click();
  await expect(
    description.getByRole("button", { name: "Expand description" })
  ).toBeVisible();
  await expect
    .poll(async () => Math.abs((await height()) - before))
    .toBeLessThan(2);
});

test("on a phone a tap shows or hides the controls and the centre button plays", async ({
  page,
}) => {
  test.skip(hasDesktopPlayerChrome(page), "phone player only");
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await morphDone(page);
  const video = page.locator("video").first();
  const paused = () => video.evaluate((v: HTMLVideoElement) => v.paused);
  // The player autoplays on loadedmetadata; pausing before that would be
  // undone by it, so wait for metadata, then for the player to show paused.
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThanOrEqual(1);
  await video.evaluate((v: HTMLVideoElement) => v.pause());
  await expect(page.getByRole("button", { name: "Play video" })).toBeAttached();
  const bar = page.locator(".player-controlbar");
  await expect(bar).toHaveAttribute("data-visible", "true");

  const box = (await video.boundingBox())!;
  const tapPicture = () =>
    page.touchscreen.tap(box.x + box.width / 4, box.y + box.height / 4);
  // A tap on the picture toggles the controls, not playback. They stay hidden:
  // the mouse move browsers send after a tap used to bring them back at once.
  await tapPicture();
  await page.waitForTimeout(300);
  await expect(bar).toHaveAttribute("data-visible", "false");
  expect(await paused()).toBe(true);
  await tapPicture();
  await expect(bar).toHaveAttribute("data-visible", "true");
  expect(await paused()).toBe(true);

  // The centre button plays and pauses.
  await page.getByRole("button", { name: "Play video" }).tap();
  await expect.poll(paused).toBe(false);
  await page.getByRole("button", { name: "Pause video" }).tap();
  await expect.poll(paused).toBe(true);
  await expect(page.getByRole("button", { name: "Play video" })).toBeAttached();

  // The control bar's fade passes taps through to the picture.
  const barBox = (await bar.boundingBox())!;
  await page.touchscreen.tap(box.x + box.width / 2, barBox.y + 8);
  await expect(bar).toHaveAttribute("data-visible", "false");
});

test("on a phone a tap keeps the controls up for a while, and a touch on them longer", async ({
  page,
}) => {
  test.skip(hasDesktopPlayerChrome(page), "phone player only");
  await page.goto("/");
  // Clicked, not tapped: the mouse stays where the card was, below the player.
  // After a tap the browser moves back to it, which looked like the mouse
  // leaving the player.
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await morphDone(page);
  const video = page.locator("video").first();
  await video.evaluate((v: HTMLVideoElement) => {
    v.loop = true;
    v.muted = true;
    return v.play();
  });
  const bar = page.locator(".player-controlbar");
  const box = (await video.boundingBox())!;
  await page.mouse.move(box.x + 20, box.y + box.height + 150);
  // How long the controls stayed after the last touch, by the page's own
  // clock: a busy machine can only make it longer.
  await bar.evaluate((el) => {
    const w = window as unknown as { touched: number; stayed: number[] };
    w.stayed = [];
    document.addEventListener(
      "touchstart",
      () => (w.touched = performance.now()),
      true
    );
    new MutationObserver(() => {
      if (el.dataset.visible === "false")
        w.stayed.push(performance.now() - w.touched);
    }).observe(el, { attributeFilter: ["data-visible"] });
  });
  const stayed = () =>
    page.evaluate(() => (window as unknown as { stayed: number[] }).stayed);
  await expect(bar).toHaveAttribute("data-visible", "false");
  await page.evaluate(() => {
    (window as unknown as { stayed: number[] }).stayed = [];
  });

  // The picture alone.
  await page.touchscreen.tap(box.x + box.width / 4, box.y + box.height / 4);
  await expect.poll(async () => (await stayed()).length).toBe(1);
  expect((await stayed())[0]).toBeGreaterThan(2000);

  // The picture, then the controls: the time starts again at the last touch.
  await page.touchscreen.tap(box.x + box.width / 4, box.y + box.height / 4);
  await expect(bar).toHaveAttribute("data-visible", "true");
  await page.waitForTimeout(1000);
  await bar.getByText(/^\d+:\d+ \/ \d+:\d+$/).tap();
  await expect.poll(async () => (await stayed()).length).toBe(2);
  expect((await stayed())[1]).toBeGreaterThan(2000);
});

test("a watch address without a video says so and leads back", async ({
  page,
}) => {
  for (const address of ["/watch/abc", "/watch"]) {
    await page.goto(address);
    await expect(
      page.getByText("There is no video at this address.")
    ).toBeVisible();
  }
  await page.getByRole("link", { name: "Back", exact: true }).click();
  await expect(videoCard(page, "Kiln fire").first()).toBeVisible();
});
