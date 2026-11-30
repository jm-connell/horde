import { expect, test } from "./fixtures";

/**
 * The page's overlay scroll thumb shows while the page scrolls, not while a
 * box inside it does (a live chat following new messages scrolls its list
 * every few seconds).
 */
test("only the page's own scrolling reveals its scroll thumb", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1024, height: 360 });
  await page.goto("/");
  await expect(page.locator(".video-grid").first()).toBeVisible();
  // Tall enough that the page scrolls, with a box of its own that scrolls.
  await page.evaluate(() => {
    const main = document.querySelector("main") ?? document.body;
    const box = document.createElement("div");
    box.id = "inner-box";
    box.style.cssText = "height: 120px; overflow-y: auto;";
    box.innerHTML = '<div style="height: 2000px"></div>';
    const filler = document.createElement("div");
    filler.style.height = "2000px";
    main.prepend(box, filler);
  });
  const thumb = page.locator('[data-horde="page-scroll"]');
  await expect(thumb).toBeAttached();
  await expect(thumb).not.toHaveAttribute("data-active", "true");

  await page.evaluate(() => {
    const box = document.getElementById("inner-box")!;
    box.scrollTop = 400;
  });
  await page.waitForTimeout(150);
  await expect(thumb).not.toHaveAttribute("data-active", "true");

  await page.evaluate(() => window.scrollTo(0, 300));
  await expect(thumb).toHaveAttribute("data-active", "true");
});
