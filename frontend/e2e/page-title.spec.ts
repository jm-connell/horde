import { ACCOUNTS } from "./accounts";
import {
  anonymousContext,
  CSRF_HEADERS,
  expect,
  openNav,
  openSearchBox,
  signInWithForm,
  test,
  videoCard,
} from "./fixtures";

/** The name of the browser's tab, which bookmarks and the history take over. */

test("the tab is named after the page", async ({ page }) => {
  await page.goto("/");
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(page).toHaveTitle("Horde");
  await openNav(page, "Settings");
  await expect(page).toHaveTitle("Settings · Horde");
  await page.goto("/account");
  await expect(page).toHaveTitle("Account settings · Horde");
  await page.goto("/?channel=Northwind");
  await expect(page).toHaveTitle("Northwind · Horde");

  await openNav(page, "Playlists");
  await expect(page).toHaveTitle("Playlists · Horde");
  const playlist = page.getByRole("heading", { name: "Watch later", level: 3 });
  await playlist.click();
  await expect(page).toHaveTitle("Watch later · Horde");
  await playlist.click();
  await expect(page).toHaveTitle("Playlists · Horde");

  await (await openSearchBox(page)).fill("kiln");
  await expect(page).toHaveTitle("Search: kiln · Horde");
  await openNav(page, "Home");
  await expect(page).toHaveTitle("Horde");
});

test("a video names the tab once it has loaded, and only then", async ({
  page,
}) => {
  let answer = () => {};
  const asked = new Promise<void>((resolve) => (answer = resolve));
  await page.route(/\/api\/videos\/\d+$/, async (route) => {
    await asked;
    await route.continue();
  });
  await page.goto("/settings");
  await expect(page).toHaveTitle("Settings · Horde");
  await page.evaluate(() => {
    const names: string[] = [];
    Object.assign(window, { names });
    new MutationObserver(() => names.push(document.title)).observe(
      document.querySelector("title")!,
      { childList: true, characterData: true, subtree: true }
    );
  });
  await openNav(page, "Home");
  await videoCard(page, "Kiln fire").click();
  await expect(page).toHaveURL(/\/watch\//);
  await expect(page).toHaveTitle("Horde");
  answer();
  await expect(page).toHaveTitle("Kiln fire · Horde");
  // A tab that changes its name as the video plays is read out each time.
  await expect
    .poll(() =>
      page.evaluate(() => document.querySelector("video")?.currentTime ?? 0)
    )
    .toBeGreaterThan(2);
  expect(
    await page.evaluate(() => (window as unknown as { names: string[] }).names)
  ).toEqual(["Horde", "Kiln fire · Horde"]);
});

test("a stream has its title in the tab", async ({ page }) => {
  await page.route(/\/api\/preview\//, (route) =>
    /\/meta\?/.test(route.request().url())
      ? route.fulfill({
          json: {
            id: "abc123",
            title: "Ridge walk at dusk",
            channel: "Trailhead",
            channel_url: null,
            description: null,
            duration: 600,
            thumbnail_url: null,
            source_url: "https://www.youtube.com/watch?v=abc123",
            library_video_id: null,
            subtitles: [],
            available_presets: [],
          },
        })
      : route.fulfill({ status: 404, json: { detail: "none", code: "x" } })
  );
  await page.goto(
    `/watch?url=${encodeURIComponent("https://www.youtube.com/watch?v=abc123")}`
  );
  await expect(page).toHaveTitle("Ridge walk at dusk · Horde");
});

test("an ended session takes the title with it", async ({
  browser,
  baseURL,
}) => {
  // The seeded sessions are shared by every spec: sign in fresh and end that.
  const ctx = await anonymousContext(browser, baseURL);
  const tab = await ctx.newPage();
  await tab.goto("/");
  await expect(tab).toHaveTitle("Horde");
  await signInWithForm(tab, "member", ACCOUNTS.member.password);
  await openNav(tab, "Playlists");
  const playlist = tab.getByRole("heading", { name: "Evening set", level: 3 });
  await playlist.click();
  await expect(tab).toHaveTitle("Evening set · Horde");
  const logout = await ctx.request.post("/api/auth/logout", {
    headers: CSRF_HEADERS,
  });
  expect(logout.ok()).toBeTruthy();
  // Anything that asks the server finds out.
  await expect(async () => {
    if (!/\/login/.test(tab.url())) await playlist.click({ timeout: 1_000 });
    await expect(tab).toHaveURL(/\/login/, { timeout: 2_000 });
  }).toPass();
  await expect(tab).toHaveTitle("Horde");
  await ctx.close();
});
