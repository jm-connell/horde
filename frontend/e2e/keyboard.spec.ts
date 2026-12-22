import type { Page } from "@playwright/test";
import { CSRF_HEADERS, expect, test, videoCard } from "./fixtures";

const insideDialog = (page: Page) =>
  page.evaluate(() => {
    const dialog = document.querySelector('[role="dialog"]');
    return !!dialog && dialog.contains(document.activeElement);
  });

test("a confirm dialog traps Tab, closes on Escape and restores focus", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByRole("heading", { name: "Evening set", level: 3 }).click();
  const trigger = page.getByRole("button", { name: "Delete", exact: true });
  await trigger.focus();
  await trigger.press("Enter");
  const dialog = page.getByRole("dialog", { name: "Delete this playlist?" });
  await expect(dialog).toBeVisible();
  await expect.poll(() => insideDialog(page)).toBe(true);

  // Tab and Shift+Tab cycle inside the dialog and never reach the page behind.
  for (let i = 0; i < 5; i += 1) {
    await page.keyboard.press("Tab");
    expect(await insideDialog(page)).toBe(true);
  }
  for (let i = 0; i < 5; i += 1) {
    await page.keyboard.press("Shift+Tab");
    expect(await insideDialog(page)).toBe(true);
  }

  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("menus support arrow keys and Escape returns focus to the trigger", async ({
  page,
}) => {
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  const trigger = page.getByTitle("More actions");
  await trigger.click();
  const menu = page.getByRole("menu", { name: "Video actions" });
  await expect(menu).toBeVisible();
  const items = menu.getByRole("menuitem");
  const checkbox = menu.getByRole("menuitemcheckbox");
  await expect(trigger).toHaveAttribute("aria-expanded", "true");
  await expect(items.first()).toBeFocused(); // "Edit details"

  await page.keyboard.press("ArrowDown");
  await expect(items.nth(1)).toBeFocused(); // "Add note"
  await page.keyboard.press("ArrowDown");
  await expect(checkbox).toBeFocused(); // "Autoplay related"
  await page.keyboard.press("End");
  await expect(items.last()).toBeFocused(); // "Delete"
  await page.keyboard.press("ArrowDown"); // wraps
  await expect(items.first()).toBeFocused();
  await page.keyboard.press("Home");
  await expect(items.first()).toBeFocused();

  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
});

test("single-key shortcuts can be switched off; arrows still seek", async ({
  page,
}) => {
  const openWatch = async () => {
    await page.goto("/");
    await videoCard(page, "Aurora Drift").first().click();
    await expect(
      page.getByRole("heading", { name: "Aurora Drift", level: 1 })
    ).toBeVisible();
    await page
      .locator("video")
      .first()
      .evaluate(async (v: HTMLVideoElement) => {
        v.muted = true;
        if (v.readyState < 1) {
          await new Promise((r) =>
            v.addEventListener("loadedmetadata", r, { once: true })
          );
        }
        v.pause();
        v.currentTime = 1;
      });
    // Move focus off any control so keys reach the page-level handler.
    await page.locator("h1").click();
  };
  const paused = () =>
    page
      .locator("video")
      .first()
      .evaluate((v: HTMLVideoElement) => v.paused);
  const time = () =>
    page
      .locator("video")
      .first()
      .evaluate((v: HTMLVideoElement) => v.currentTime);

  // Default: "k" toggles playback.
  await openWatch();
  await page.keyboard.press("k");
  await expect.poll(paused).toBe(false);

  // Turn the shortcuts off in Settings > Playback.
  await page.goto("/settings?tab=playback");
  const toggle = page.getByRole("switch", {
    name: /Single-character hotkeys/,
  });
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  await page.waitForResponse(
    (r) =>
      r.url().includes("/api/settings") &&
      r.request().method() === "PATCH" &&
      r.ok()
  );

  await openWatch();
  expect(await paused()).toBe(true);
  await page.keyboard.press("k");
  await page.keyboard.press(" ");
  await page.waitForTimeout(300);
  expect(await paused()).toBe(true);

  const before = await time();
  await page.keyboard.press("ArrowRight");
  await expect.poll(time).toBeGreaterThanOrEqual(before + 4);
});

test("a rebound hotkey drives the player and focuses search", async ({
  page,
}) => {
  await page.goto("/settings?tab=playback");
  const playPause = page.getByRole("button", { name: /^Play \/ pause:/ });
  await expect(playPause).toHaveText("Space / K");
  await playPause.click();
  await expect(playPause).toHaveText("Press a key…");
  await page.keyboard.press("j");
  await expect(playPause).toHaveText("J");
  await page.waitForResponse(
    (r) =>
      r.url().includes("/api/settings") &&
      r.request().method() === "PATCH" &&
      r.ok()
  );

  // "/" focuses the nav search from any page.
  await page.locator("h1").click();
  await page.keyboard.press("/");
  await expect(
    page.getByRole("searchbox", { name: "Search library" })
  ).toBeFocused();

  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  const video = page.locator("video").first();
  await video.evaluate(async (v: HTMLVideoElement) => {
    v.muted = true;
    if (v.readyState < 1) {
      await new Promise((r) =>
        v.addEventListener("loadedmetadata", r, { once: true })
      );
    }
    v.pause();
  });
  await page.locator("h1").click();
  const paused = () => video.evaluate((v: HTMLVideoElement) => v.paused);
  await page.keyboard.press("k");
  await page.waitForTimeout(300);
  expect(await paused()).toBe(true);
  await page.keyboard.press("j");
  await expect.poll(paused).toBe(false);
});

test("arrow keys in the recent searches move through them, not the player", async ({
  page,
}) => {
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ui: { search_history: ["one", "two", "three"] } },
  });
  expect(saved.ok()).toBe(true);
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  const volume = () =>
    page
      .locator("video")
      .first()
      .evaluate((v: HTMLVideoElement) => v.volume);
  const before = await volume();

  const box = page.getByPlaceholder("Search", { exact: true });
  await box.focus();
  const recent = page.getByRole("list", { name: "Recent searches" });
  const entry = (name: string) =>
    recent.getByRole("button", { name, exact: true });
  await box.press("ArrowDown");
  await expect(entry("one")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(entry("two")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowUp");
  await expect(entry("two")).toBeFocused();
  expect(await volume()).toBe(before);

  // Enter runs it; the list goes, and does not come back once the box is
  // cleared without being focused.
  await page.keyboard.press("Enter");
  await expect(box).toHaveValue("two");
  await expect(recent).toHaveCount(0);
  await page.getByRole("link", { name: "HORDE" }).click();
  await expect(box).toHaveValue("");
  await expect(recent).toHaveCount(0);
});

test("a select moves with Home, End and typed letters, like a native one", async ({
  page,
}) => {
  await page.goto("/");
  const sort = page.getByRole("button", { name: "Sort library" });
  await expect(sort).toHaveAccessibleName("Sort library: Recently added");
  await sort.focus();

  // Typing on the closed select opens it at the next option starting with
  // what was typed.
  await page.keyboard.type("ti");
  await expect(sort).toHaveAttribute("aria-expanded", "true");
  await expect(sort).toHaveAccessibleName("Sort library: Title");
  await page.keyboard.press("End");
  await expect(sort).toHaveAccessibleName("Sort library: Random");
  await page.keyboard.press("Home");
  await expect(sort).toHaveAccessibleName("Sort library: Recently added");
  // The same letter again steps on through the options that start with it.
  await page.keyboard.type("r");
  await expect(sort).toHaveAccessibleName("Sort library: Random");
  await page.keyboard.type("r");
  await expect(sort).toHaveAccessibleName("Sort library: Recently added");

  // At the end already, the keys stay put: picking Random again would
  // reshuffle the library and fetch it again.
  const seed = () =>
    page.evaluate(() => {
      const key = Object.keys(localStorage).find((k) =>
        k.endsWith("library-sort")
      );
      return key
        ? (JSON.parse(localStorage.getItem(key)!).randomSeed ?? null)
        : null;
    });
  await page.keyboard.press("End");
  await expect(sort).toHaveAccessibleName("Sort library: Random");
  await expect.poll(seed).not.toBeNull();
  const shuffled = await seed();
  await page.waitForTimeout(20); // a new shuffle would take a later time
  await page.keyboard.press("End");
  await page.keyboard.press("ArrowDown");
  await page.waitForTimeout(200);
  expect(await seed()).toBe(shuffled);

  await page.keyboard.press("Enter");
  await expect(sort).toHaveAttribute("aria-expanded", "false");
  await expect(sort).toHaveAccessibleName("Sort library: Random");
});

test("a select shows its chosen option when it opens again", async ({
  page,
}) => {
  await page.goto("/download");
  const quality = page.getByRole("button", { name: /^Quality: / });
  await quality.click();
  const options = page.getByRole("listbox").getByRole("option");
  // More options than the list shows at once.
  expect(await options.count()).toBeGreaterThan(7);
  await page.keyboard.press("End");
  await expect(options.last()).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("listbox")).toHaveCount(0);

  await quality.click();
  await expect(options.last()).toBeInViewport();
});

test("a letter typed into a select on the Watch page does not reach the player", async ({
  page,
}) => {
  // Cedar Notes has a source link, so its menu offers Change resolution.
  await page.goto("/");
  await videoCard(page, "Cedar Notes").first().click();
  await expect(
    page.getByRole("heading", { name: "Cedar Notes", level: 1 })
  ).toBeVisible();
  const video = page.locator("video").first();
  await video.evaluate(async (v: HTMLVideoElement) => {
    v.muted = true;
    if (v.readyState < 1) {
      await new Promise((r) =>
        v.addEventListener("loadedmetadata", r, { once: true })
      );
    }
    v.pause();
  });
  await page.getByTitle("More actions").click();
  const change = page.getByRole("menuitem", { name: "Change resolution" });
  await change.scrollIntoViewIfNeeded();
  await change.click();
  const quality = page
    .getByRole("dialog", { name: "Change resolution" })
    .getByRole("button", { name: /^Quality/ });
  await quality.focus();

  // "k" is play/pause and the arrows set the volume; here they belong to the
  // quality list.
  const volume = await video.evaluate((v: HTMLVideoElement) => v.volume);
  await page.keyboard.press("ArrowDown");
  await expect(quality).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Enter");
  await expect(quality).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("k");
  await expect(quality).toHaveAttribute("aria-expanded", "true");
  await page.waitForTimeout(300);
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  expect(await video.evaluate((v: HTMLVideoElement) => v.volume)).toBe(volume);
});

// These answer API calls with page.route. Once the service worker takes over
// the page, it would fetch them itself and bypass the route.
test.describe("with API responses stubbed", () => {
  test.use({ serviceWorkers: "block" });

  test("the channel box highlights only the channels it lists, and keeps the highlight in view", async ({
    page,
  }) => {
    const channels = Array.from({ length: 60 }, (_, i) => ({
      channel: `Channel ${String(i + 1).padStart(2, "0")}`,
      count: 1,
    }));
    await page.goto("/");
    await page.route(
      (url) =>
        url.pathname === "/api/channels" &&
        url.searchParams.get("sort") === "alphabetical",
      (route) => route.fulfill({ json: channels })
    );
    await page
      .locator("[data-horde='video-card']", { hasText: "Kiln fire" })
      .click();
    await page.getByTitle("More actions").click();
    await page.getByRole("menuitem", { name: "Edit details" }).click();

    const box = page.getByRole("combobox", { name: "Channel name" });
    await box.fill("");
    const list = page.getByRole("listbox", { name: "Channels" });
    // At most 50 are listed; the arrows stop at the last one shown.
    await expect(list.getByRole("option")).toHaveCount(50);
    for (let i = 0; i < 60; i += 1) await box.press("ArrowDown");
    const last = list.getByRole("option", { name: "Channel 50" });
    await expect(last).toHaveAttribute("aria-selected", "true");
    await expect(box).toHaveAttribute(
      "aria-activedescendant",
      (await last.getAttribute("id"))!
    );
    await expect(last).toBeInViewport();

    await box.press("Enter");
    await expect(box).toHaveValue("Channel 50");
  });

  test("the add-video search keeps the highlighted suggestion in view", async ({
    page,
  }) => {
    // More matches than the seeded library has, so the list overflows its box.
    const videos = Array.from({ length: 8 }, (_, i) => ({
      id: 9001 + i,
      title: `Episode ${i + 1}`,
      channel: "Test channel",
      published_at: null,
      source_url: null,
      file_path: `episode-${i + 1}.mp4`,
      status: "ready",
    }));
    await page.goto("/playlists");
    await page.getByRole("heading", { name: "Evening set", level: 3 }).click();
    await page.route(
      (url) => url.pathname === "/api/videos",
      (route) => route.fulfill({ json: { items: videos, next_cursor: null } })
    );
    await page.getByRole("button", { name: "Add video", exact: true }).click();
    const box = page
      .getByRole("combobox", {
        name: "Search library or paste a download link",
      })
      .locator("visible=true");
    await box.fill("Episode");
    const options = page.getByRole("listbox").getByRole("option");
    await expect(options).toHaveCount(8);
    // The list is taller than its box, so the last suggestion starts hidden.
    await expect(options.first()).toBeInViewport();
    const last = options.last();
    await expect(last).not.toBeInViewport();

    for (let i = 0; i < 10; i += 1) await box.press("ArrowDown");
    await expect(last).toHaveAttribute("aria-selected", "true");
    await expect(last).toBeInViewport();
  });
});
