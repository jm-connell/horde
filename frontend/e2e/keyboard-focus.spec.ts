import type { Page } from "@playwright/test";
import { expect, test, videoCard } from "./fixtures";

/** What a person who uses the keyboard alone, or large text, ran into. */

const focused = (page: Page) =>
  page.evaluate(() => document.activeElement?.getAttribute("title") ?? "");

async function openPlaying(page: Page) {
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  await page
    .locator("video")
    .first()
    .evaluate((v: HTMLVideoElement) => {
      v.muted = true;
      v.loop = true;
      return v.play();
    });
}

test.describe("keyboard alone", () => {
  test("the size settings take Enter and Space", async ({ page }) => {
    await page.goto("/settings?tab=appearance");
    const size = page.getByRole("group", { name: "Interface size" });
    await size.getByRole("button", { name: "Large", exact: true }).focus();
    await page.keyboard.press("Enter");
    await expect(
      size.getByRole("button", { name: "Large", exact: true })
    ).toHaveAttribute("aria-pressed", "true");
    await size.getByRole("button", { name: "Small", exact: true }).focus();
    await page.keyboard.press("Space");
    await expect(
      size.getByRole("button", { name: "Small", exact: true })
    ).toHaveAttribute("aria-pressed", "true");
  });

  test("focus brings the player's hidden controls back", async ({ page }) => {
    await openPlaying(page);
    const bar = page.locator(".player-controlbar");
    await page.mouse.move(5, 5);
    await expect(bar).toHaveCSS("opacity", "0", { timeout: 10_000 });
    // As Tab does: focus that shows.
    await page.keyboard.press("Tab");
    await bar.getByRole("button", { name: "Mute" }).focus();
    await expect(bar).toHaveCSS("opacity", "1");
  });

  test("Theater and Fit keep the focus on their button", async ({ page }) => {
    await openPlaying(page);
    const bar = page.locator(".player-controlbar");
    for (const [name, title] of [
      ["Theater", "Theater mode (t)"],
      ["Fit window", "Fit window (f)"],
    ]) {
      const toggle = bar.getByRole("button", { name });
      const on = (await toggle.getAttribute("aria-pressed")) === "true";
      await page.keyboard.press("Tab");
      await toggle.focus();
      for (const now of [!on, on]) {
        await page.keyboard.press("Enter");
        await expect(toggle).toHaveAttribute("aria-pressed", String(now));
        await expect.poll(() => focused(page)).toBe(title);
      }
    }
  });

  test("a dialog opened from a menu gives the focus back to its button", async ({
    page,
  }) => {
    await page.goto("/");
    await videoCard(page, "Kiln fire").click();
    const trigger = page.getByTitle("More actions");
    await trigger.focus();
    await page.keyboard.press("Enter");
    await expect(
      page.getByRole("menu", { name: "Video actions" })
    ).toBeVisible();
    await expect(page.getByRole("menuitem").first()).toBeFocused();
    await page.keyboard.press("End");
    await page.keyboard.press("Enter"); // Delete
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
  });

  test("the menu scrolls in a low window", async ({ page }) => {
    // A 1440 x 900 screen at 200% zoom.
    await page.setViewportSize({ width: 720, height: 450 });
    await page.goto("/");
    const toggle = page.getByRole("button", { name: "Toggle navigation menu" });
    await toggle.click();
    const last = page.getByRole("button", { name: "Sign out" });
    await last.scrollIntoViewIfNeeded();
    await expect(last).toBeInViewport({ ratio: 1 });
    await last.focus();
    await page.keyboard.press("Escape");
    await expect(toggle).toBeFocused();
  });

  test("the menu does not let the focus go to the page under it", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 720, height: 900 });
    await page.goto("/");
    await expect(videoCard(page, "Kiln fire")).toBeVisible();
    const toggle = page.getByRole("button", { name: "Toggle navigation menu" });
    const menu = page.locator("[data-horde='nav-menu']");
    await toggle.focus();
    await page.keyboard.press("Enter");
    // Into the menu, as other menus.
    await expect(menu.getByRole("link").first()).toBeFocused();
    const stops =
      (await menu.getByRole("link").count()) +
      (await menu.getByRole("button").count());
    for (let i = 1; i < stops; i++) await page.keyboard.press("Tab");
    await expect(menu.getByRole("button", { name: "Sign out" })).toBeFocused();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");

    // On to the page, which is no longer covered.
    await page.keyboard.press("Tab");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("main :focus")).toHaveCount(1);

    // Backwards out of it: the bar, where its button is.
    await toggle.focus();
    await page.keyboard.press("Enter");
    await expect(menu.getByRole("link").first()).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("[data-horde='nav'] :focus")).toHaveCount(1);
  });
});

test("the channel's buttons fit a phone at the largest sizes", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() =>
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ fontSize: "xl", textSize: "xl" })
    )
  );
  await page.route(/\/api\/channels(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const rows = (await response.json()) as { channel: string }[];
    await route.fulfill({
      response,
      json: rows.map((row) =>
        row.channel === "Kiln"
          ? { ...row, channel_url: "https://www.youtube.com/@kiln" }
          : row
      ),
    });
  });
  await page.route(/\/api\/channels\/feed\?/, (route) =>
    route.fulfill({
      json: { channel: "Kiln", entries: [], has_more: false },
    })
  );
  await page.route(/\/api\/ask\/channels$/, (route) =>
    route.fulfill({
      json: {
        items: [
          {
            id: 7,
            channel_url: "https://youtube.com/@kiln",
            channel_name: "Kiln",
            status: "ready",
            include_streams: false,
            max_videos: null,
            limit: 500,
            channel_total: 2310,
            videos: 500,
            fetched: 480,
            pending: 0,
            no_captions: 20,
            unavailable: 0,
            passages: 9000,
            last_listed_at: "2026-01-01T00:00:00Z",
            last_error: null,
            created_at: "2026-01-01T00:00:00Z",
          },
        ],
        available: true,
      },
    })
  );
  await page.goto("/?channel=Kiln");
  await expect(page.getByRole("link", { name: "Download…" })).toBeVisible();
  await page.screenshot({});
  await expect(
    page.getByRole("button", { name: "Channel settings" })
  ).toBeInViewport({ ratio: 1 });
});

test("text that is no link is refused out loud", async ({ page }) => {
  await page.goto("/download");
  const box = page.locator("main textarea, main input").first();
  await box.fill("my favourite cake recipe");
  await box.press("Enter");
  await expect(
    page.getByRole("alert").filter({ hasText: "not a web link" }).first()
  ).toBeVisible();
});
