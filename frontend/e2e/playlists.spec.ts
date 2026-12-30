import { contextAs, CSRF_HEADERS, expect, test } from "./fixtures";

test("playlists expand, create, and keep the subscribe form closed", async ({
  page,
}) => {
  await page.goto("/playlists");
  await expect(page.getByLabel("Create or Import playlist")).toBeVisible();
  await expect(page.getByRole("button", { name: "Subscribe" })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Max resolution" })
  ).not.toBeInViewport(); // folded away until a link is pasted

  await page.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(page.getByRole("button", { name: "Play all" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Aurora Drift/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Harbor Lights/ })).toBeVisible();

  await page.getByPlaceholder("Playlist name").fill("Weekend mix");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page).toHaveURL(/open=\d+/);
  await expect(
    page.getByRole("heading", { name: "Weekend mix", level: 3 })
  ).toBeVisible();
  await expect(page.getByText("No videos yet.")).toBeVisible();

  await page
    .getByPlaceholder("New playlist name or YouTube link")
    .fill("https://example.invalid/playlist?list=e2e");
  await expect(page.getByRole("button", { name: "Subscribe" })).toBeEnabled();
});

test("a double click on Create makes one playlist", async ({ page }) => {
  let created = 0;
  await page.route(/\/api\/playlists$/, async (route) => {
    if (route.request().method() === "POST") created += 1;
    await route.continue();
  });
  await page.goto("/playlists");
  await page.getByPlaceholder("Playlist name").fill("Clicked twice");
  await page.getByRole("button", { name: "Create" }).dblclick();
  await expect(page).toHaveURL(/open=\d+/);
  await expect(
    page.getByRole("heading", { name: "Clicked twice", level: 3 })
  ).toHaveCount(1);
  expect(created).toBe(1);
});

test("a playlist just made is first in the list, and the page stays put", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const name of ["One", "Two", "Three", "Four", "Five"]) {
    const made = await page.request.post("/api/playlists", {
      headers: CSRF_HEADERS,
      data: { name },
    });
    expect(made.ok()).toBe(true);
  }
  await page.goto("/playlists");
  const rows = page.locator("[id^='playlist-row-']");
  await expect(rows).toHaveCount(7);
  // The new one is in its place before the list is read again.
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/playlists$/, async (route) => {
    if (route.request().method() === "GET") await gate;
    await route.continue();
  });
  const again = page.waitForResponse(
    (r) => /\/api\/playlists$/.test(r.url()) && r.request().method() === "GET"
  );
  const field = page.getByPlaceholder("New playlist name or YouTube link");
  await field.fill("Six");
  await field.press("Enter");
  await expect(rows.first()).toContainText("Six");
  await expect(page.getByText("No videos yet.")).toBeVisible();
  release();
  await again;
  // Nothing slides under the top bar, also not a moment later.
  await page.waitForTimeout(600);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await expect(field).toBeFocused();
  await expect(rows.first()).toContainText("Six");
});

test("an address of no playlist, or of someone else's private one, says so", async ({
  page,
  browser,
  baseURL,
}) => {
  const made = await page.request.post("/api/playlists", {
    headers: CSRF_HEADERS,
    data: { name: "Only mine", visibility: "private" },
  });
  expect(made.ok()).toBe(true);
  const { id } = await made.json();
  const notice = "This playlist does not exist, or is not shared with you.";

  await page.goto(`/playlists/${id}`);
  await expect(
    page.getByRole("heading", { name: "Only mine", level: 3 })
  ).toBeVisible();
  await expect(page.getByText(notice)).toHaveCount(0);

  const ctx = await contextAs(browser, baseURL, "member");
  const other = await ctx.newPage();
  // The same words for both, or they would tell that the private one is there.
  for (const address of [`/playlists/${id}`, "/playlists/999999"]) {
    await other.goto(address);
    await expect(other.getByText(notice)).toBeVisible();
  }
  await other.goto("/playlists?open=nonsense");
  await expect(other.getByText(notice)).toBeVisible();
  // Opening another one from the list below takes the notice away.
  await other.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(other.getByRole("button", { name: "Play all" })).toBeVisible();
  await expect(other.getByText(notice)).toHaveCount(0);
  await ctx.close();
});
