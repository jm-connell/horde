import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const extraCss = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../docs/stylesheets/extra.css"
);

// The wiki is not built for these tests, so this is its stylesheet on a stand-in
// for the theme's page: in a narrow window its search is a full-screen panel, a
// fixed box inside the header.
test("the wiki's search can fill a narrow window", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await page.setContent(`
    <header class="md-header" style="height: 48px">
      <div class="md-search"><div id="panel" style="position: fixed; inset: 0"></div></div>
    </header>`);
  await page.addStyleTag({ path: extraCss });
  await expect(page.locator(".md-header")).toHaveCSS("position", "sticky");

  // Not only as high as the header, which hid the results.
  expect(await page.locator("#panel").boundingBox()).toEqual({
    x: 0,
    y: 0,
    width: 390,
    height: 800,
  });
});
