import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

const CHANNEL = "https://www.youtube.com/@Northwind";
const FIELD = "Video or playlist URL (YouTube, etc.)";

/** A channel link that lists `count` videos (the e2e server never reads YouTube). */
async function stubChannel(page: Page, count: number, ready = async () => {}) {
  await page.route(/\/api\/downloads\/preview\?/, async (route) => {
    await ready();
    return route.fulfill({
      json: {
        is_playlist: true,
        title: "Northwind",
        channel: "Northwind",
        channel_url: CHANNEL,
        thumbnail_url: null,
        entry_count: count,
        available_presets: [],
        preset_sizes: {},
      },
    });
  });
  await page.route(/\/api\/playlists\/preview\?/, (route) =>
    route.fulfill({
      json: {
        title: "Northwind",
        channel: "Northwind",
        entries: Array.from({ length: count }, (_, i) => ({
          id: null,
          url: `https://www.youtube.com/watch?v=n${String(i).padStart(10, "0")}`,
          title: `Northwind part ${i + 1}`,
        })),
      },
    })
  );
  await page.route(/\/api\/playlists\/estimate$/, (route) =>
    route.fulfill({ json: { sizes: {} } })
  );
}

/** Answer imports and bulk downloads without queueing; returns what was sent. */
async function recordImports(page: Page) {
  const imports: Record<string, unknown>[] = [];
  const bulk: string[][] = [];
  await page.route(/\/api\/playlists\/import$/, (route) => {
    imports.push(route.request().postDataJSON());
    return route.fulfill({ json: { id: 9001, name: "Northwind" } });
  });
  await page.route(/\/api\/downloads\/bulk$/, (route) => {
    bulk.push(route.request().postDataJSON().urls);
    return route.fulfill({ json: { jobs: [], skipped: 1, skips: [] } });
  });
  return { imports, bulk };
}

test("a channel link waits for its videos instead of downloading as one", async ({
  page,
}) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await stubChannel(page, 3, () => held);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(page.getByText("Reading link…")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Download", exact: true })
  ).toBeDisabled();

  release();
  await expect(
    page.getByRole("button", { name: "Import 3 videos" })
  ).toBeEnabled();
});

test("a small channel is imported without asking", async ({ page }) => {
  await stubChannel(page, 100);
  const { imports } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: "Import 100 videos" }).click();
  await expect(page.getByText('Importing "Northwind"')).toBeVisible();
  expect(imports).toHaveLength(1);
});

test("a large channel asks before it queues every video", async ({ page }) => {
  await stubChannel(page, 1201);
  const { imports, bulk } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  const importAll = page.getByRole("button", { name: "Import 1201 videos" });
  await importAll.click();

  const dialog = page.getByRole("dialog", { name: "Download 1,201 videos?" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(imports).toEqual([]);
  await expect(importAll).toBeEnabled();

  await importAll.click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect(page.getByText('Importing "Northwind"')).toBeVisible();
  expect(imports).toHaveLength(1);
  expect(imports[0]!.entries).toHaveLength(1201);

  // As plain videos: the server takes 1000 links per request.
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: /Download videos/ }).click();
  await page
    .getByRole("button", { name: "Download 1201 videos", exact: true })
    .click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect(page.getByText("No new downloads — 2 skipped.")).toBeVisible();
  expect(bulk.map((urls) => urls.length)).toEqual([1000, 201]);
});

test("subscribing to a large channel on Playlists asks first", async ({
  page,
}) => {
  const sent: Record<string, unknown>[] = [];
  await page.route(/\/api\/playlists\/import$/, (route) => {
    const body = route.request().postDataJSON();
    sent.push(body);
    if (body.confirm_above != null) {
      return route.fulfill({
        status: 409,
        json: {
          detail: "This would queue 1201 videos",
          code: "large_import",
          extra: { count: 1201 },
        },
      });
    }
    return route.fulfill({ status: 400, json: { detail: "Sent", code: "x" } });
  });
  await page.goto("/playlists");
  await page.getByPlaceholder("YouTube playlist URL").fill(CHANNEL);
  const subscribe = page.getByRole("button", { name: "Subscribe" });
  await subscribe.click();
  const dialog = page.getByRole("dialog", { name: "Download 1,201 videos?" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(subscribe).toBeEnabled();
  expect(sent).toHaveLength(1);
  expect(sent[0]!.confirm_above).toBe(100);

  await subscribe.click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect(
    page.getByText("Could not subscribe to playlist: Sent")
  ).toBeVisible();
  expect(sent).toHaveLength(3);
  expect(sent[2]!.confirm_above).toBeUndefined();
});
