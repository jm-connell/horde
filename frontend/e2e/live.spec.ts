import type { Page } from "@playwright/test";
import { CSRF_HEADERS, expect, settled, test } from "./fixtures";

/**
 * Subscribed channels and the sidebar's live list. The e2e server seeds one
 * live broadcast for `@hordelive` (there is no live poller offline); it shows
 * up once the user subscribes to that channel.
 */
async function subscribeTo(page: Page, handle: string) {
  await page.goto("/subscriptions");
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill(handle);
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  const card = page
    .getByRole("list", { name: "Subscriptions" })
    .getByRole("listitem")
    .filter({ hasText: /hordelive/i });
  await expect(card).toBeVisible();
  return card;
}

test("subscribing to a live channel lists it quietly in the sidebar", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator('[data-horde="live-now"]')).toHaveCount(0);

  await subscribeTo(page, "@HordeLive");

  await page.goto("/");
  const live = page.getByRole("region", { name: "Live now" });
  await expect(live).toBeVisible();
  const row = live.getByRole("button", { name: /Horde Live/ });
  await expect(row).toContainText("Late night speedruns");
  await expect(row).toContainText("Celeste");
  await expect(row).toContainText("1.2K watching");

  // The setting hides it again.
  await page.goto("/settings?tab=library");
  const toggle = page.getByRole("switch", { name: /Show live streams/ });
  await expect(toggle).toBeChecked();
  const saved = page.waitForResponse((response) => {
    const request = response.request();
    if (!response.url().includes("/api/settings")) return false;
    if (request.method() !== "PATCH" || !response.ok()) return false;
    const ui = (request.postDataJSON() as { ui?: Record<string, unknown> }).ui;
    return ui?.show_live_streams === false;
  });
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await saved;
  await page.goto("/");
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Live now" })).toHaveCount(0);
});

test("a subscribed channel that is live says so beside its name", async ({
  page,
}) => {
  const card = await subscribeTo(page, "@hordelive");
  await expect(
    card.getByRole("link", { name: /^Watch .* live$/ })
  ).toHaveAttribute("href", /\/watch\?url=/);
});

test("unsubscribing removes the live entry", async ({ page }) => {
  const card = await subscribeTo(page, "@hordelive");
  await card.getByRole("button", { name: /^Settings for / }).click();
  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  await sheet
    .getByRole("switch", { name: "Subscribe to this channel" })
    .click();
  await sheet.getByRole("button", { name: "Close channel settings" }).click();
  await expect(sheet).toHaveCount(0);
  await expect(card).toHaveCount(0);
  await settled(page);
  await page.goto("/");
  await expect(page.locator("[data-horde='video-card']").first()).toBeVisible();
  await expect(page.getByRole("region", { name: "Live now" })).toHaveCount(0);
});

test("viewers move to the thumbnail when the channel's name is too long", async ({
  page,
}) => {
  const follow = await page.request.put("/api/follows", {
    headers: CSRF_HEADERS,
    data: { channel_url: "https://youtube.com/@hordelive", channel_name: null },
  });
  expect(follow.ok()).toBe(true);
  const longName = "The Late Night Speedrunning and Retro Games Society Live";
  await page.route(/\/api\/discover\/feed\?/, async (route) => {
    const response = await route.fetch();
    const body = (await response.text()).replaceAll('"Horde Live"', () =>
      JSON.stringify(longName)
    );
    await route.fulfill({ response, body });
  });
  try {
    await page.addInitScript(() =>
      localStorage.setItem("horde.home.tab", "recommended")
    );
    await page.goto("/");
    const card = page
      .locator("[data-horde='feed-card']")
      .filter({ hasText: "Late night speedruns" });
    await expect(card).toContainText(longName);
    await expect(card.locator("[data-horde='live-viewers']")).toHaveCount(1);
    await expect(card.locator("[data-preview-frame]")).toContainText(
      "1.2K watching"
    );
  } finally {
    await page.request.delete(
      "/api/follows?channel_url=https%3A%2F%2Fyoutube.com%2F%40hordelive",
      { headers: CSRF_HEADERS }
    );
  }
});

test("on a phone, Recommended picks up a stream found after it opened", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const url = "https://youtube.com/@hordelive";
  await page.request.put("/api/follows", {
    headers: CSRF_HEADERS,
    data: { channel_url: url, channel_name: null },
  });
  // The server looks for live streams only while somebody asks who is live, so
  // the feed knows of none until then.
  let asked = 0;
  await page.route(/\/api\/live$/, (route) => {
    asked += 1;
    return route.fallback();
  });
  await page.route(/\/api\/discover\/feed/, async (route) => {
    const response = await route.fetch();
    const feed = (await response.json()) as {
      items: { reason: { kind: string } }[];
    };
    if (asked === 0)
      feed.items = feed.items.filter((i) => i.reason.kind !== "live");
    return route.fulfill({ response, json: feed });
  });
  try {
    await page.addInitScript(() =>
      localStorage.setItem("horde.home.tab", "recommended")
    );
    await page.goto("/");
    await expect(
      page.locator(".group\\/rec").filter({ hasText: "Late night speedruns" })
    ).toBeVisible();
    expect(asked).toBeGreaterThan(0);
  } finally {
    await page.request.delete(
      `/api/follows?channel_url=${encodeURIComponent(url)}`,
      { headers: CSRF_HEADERS }
    );
  }
});

test("a live card can hide a channel's live streams without unfollowing", async ({
  page,
}) => {
  const follow = await page.request.put("/api/follows", {
    headers: CSRF_HEADERS,
    data: { channel_url: "https://youtube.com/@hordelive", channel_name: null },
  });
  expect(follow.ok()).toBe(true);
  try {
    await page.addInitScript(() =>
      localStorage.setItem("horde.home.tab", "recommended")
    );
    await page.goto("/");
    const card = page
      .locator(".group\\/rec")
      .filter({ hasText: "Late night speedruns" });
    await expect(card).toBeVisible();
    // How many watch, beside the channel's name.
    await expect(card).toContainText("Horde Live · 1.2K watching");
    await expect(
      card.locator("[data-preview-frame] [data-horde='live-viewers']")
    ).toHaveCount(0);

    // The card keeps its hover while the mouse is on the menu laid over it.
    const lit = () =>
      card.locator("[data-horde='card-picture']").evaluate((el) => {
        const s = getComputedStyle(el);
        return [s.scale, s.filter].join(" ");
      });
    const menu = card.getByRole("button", { name: "Tune recommendations" });
    await card.hover();
    await expect.poll(lit).toBe("1.05 brightness(0.6)");
    // The play mark lights up under the mouse, as "+ Queue" does.
    const play = card.locator("[data-horde='card-play']");
    const plain = await play.evaluate(
      (el) => getComputedStyle(el).backgroundColor
    );
    await card.getByRole("button", { name: "+ Queue" }).hover();
    await expect(play).toHaveCSS("background-color", plain);
    await play.hover();
    await expect(play).not.toHaveCSS("background-color", plain);
    await menu.hover();
    await expect(menu).toHaveCSS("opacity", "1");
    await page.waitForTimeout(300); // longer than the 200ms it would fade in
    expect(await lit()).toBe("1.05 brightness(0.6)");
    await menu.click();
    await page
      .getByRole("menuitem", { name: "Hide live streams from Horde Live" })
      .click();
    await expect(
      page.getByText("Live streams from Horde Live are hidden")
    ).toBeVisible();
    await expect(card).toHaveCount(0);

    // Still followed; the channel's settings can show them again.
    const items = (
      (await (await page.request.get("/api/follows")).json()) as {
        items: { channel_url: string; hide_live: boolean }[];
      }
    ).items;
    expect(items).toContainEqual(
      expect.objectContaining({
        channel_url: "https://youtube.com/@hordelive",
        hide_live: true,
      })
    );
    await page.reload();
    await expect(
      page.locator("[data-horde='video-card']").first()
    ).toBeVisible();
    await expect(page.getByText("Late night speedruns")).toHaveCount(0);
    await expect(page.getByRole("region", { name: "Live now" })).toHaveCount(0);
  } finally {
    await page.request.delete(
      "/api/follows?channel_url=https%3A%2F%2Fyoutube.com%2F%40hordelive",
      { headers: CSRF_HEADERS }
    );
  }
});
