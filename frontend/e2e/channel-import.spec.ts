import type { Page } from "@playwright/test";
import { expect, streamQueueEvents, test } from "./fixtures";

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
    page.getByRole("button", { name: "Download 3 videos" })
  ).toBeEnabled();
});

test("a small channel is imported without asking", async ({ page }) => {
  await stubChannel(page, 100);
  const { imports } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: "Download 100 videos" }).click();
  await expect(page.getByText('Downloading "Northwind"')).toBeVisible();
  expect(imports).toHaveLength(1);
});

test("a large channel asks before it queues every video", async ({ page }) => {
  await stubChannel(page, 1201);
  const { imports, bulk } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  const download = page.getByRole("button", { name: "Download 1201 videos" });
  await download.click();

  const dialog = page.getByRole("dialog", { name: "Download 1,201 videos?" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(imports).toEqual([]);
  await expect(download).toBeEnabled();

  await download.click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect(page.getByText('Downloading "Northwind"')).toBeVisible();
  expect(imports).toHaveLength(1);
  expect(imports[0]!.entries).toHaveLength(1201);

  // As plain videos: the server takes 1000 links per request.
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: /^Download videos/ }).click();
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

test("a slow channel read does not replace the link pasted after it", async ({
  page,
}) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await stubChannel(page, 3, () => held);
  await page.route(/\/api\/downloads\/preview\?.*e2eclip/, (route) =>
    route.continue()
  );
  await page.goto("/download");
  const field = page.getByPlaceholder(FIELD);
  const asked = page.waitForRequest(/\/api\/downloads\/preview\?/);
  await field.fill(CHANNEL);
  await asked;
  await field.fill("https://example.invalid/watch?v=e2eclip");
  const title = page.getByPlaceholder("Auto-detected").first();
  await expect(title).toHaveValue("E2E preview clip");

  const answered = page.waitForResponse(/preview\?.*Northwind/);
  release();
  await (await answered).finished();
  // Give a stale answer the time to be (wrongly) shown.
  await page.waitForTimeout(300);
  await expect(title).toHaveValue("E2E preview clip");
  await expect(
    page.getByRole("button", { name: /^Download( \(|$)/ })
  ).toBeEnabled();
});

test("a batch that fails part way says what was queued", async ({ page }) => {
  await stubChannel(page, 1500);
  const seeds = await (await page.request.get("/api/downloads")).json();
  let calls = 0;
  await page.route(/\/api\/downloads\/bulk$/, (route) => {
    calls += 1;
    if (calls > 1) {
      return route.fulfill({
        status: 503,
        json: { detail: "Busy", code: "service_unavailable" },
      });
    }
    const jobs = [1, 2].map((n) => ({
      ...seeds[0],
      id: 7000 + n,
      status: "queued",
      title: `Queued part ${n}`,
    }));
    return route.fulfill({ json: { jobs, skipped: 998, skips: [] } });
  });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: /^Download videos/ }).click();
  await page
    .getByRole("button", { name: "Download 1500 videos", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Download 1,500 videos" })
    .click();
  await expect(
    page.getByText("Queued 2 videos, then stopped: Busy")
  ).toBeVisible();
});

/** The queue as one running download and `waiting` queued ones behind it. */
async function stubQueue(page: Page, waiting: number) {
  await page.route(/\/api\/downloads$/, async (route) => {
    const response = await route.fetch();
    const jobs = (await response.json()) as Record<string, unknown>[];
    const seed = jobs.find((job) => job.status === "queued")!;
    const queue = Array.from({ length: waiting + 1 }, (_, i) => ({
      ...seed,
      id: 5000 + i,
      status: i === 0 ? "downloading" : "queued",
      title: i === 0 ? "Running now" : `Waiting ${i}`,
      created_at: new Date(Date.UTC(2026, 0, 1, 0, 0, i)).toISOString(),
    }));
    return route.fulfill({ response, json: queue });
  });
}

test("a short queue shows every download as a card", async ({ page }) => {
  await stubQueue(page, 10);
  await page.goto("/download");
  await expect(page.getByText("Waiting 10", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Up next/ })).toHaveCount(0);
});

test("a long queue folds the waiting downloads into a list", async ({
  page,
}) => {
  await stubQueue(page, 1200);
  const cancelled: string[] = [];
  await page.route(/\/api\/downloads\/\d+\/cancel$/, (route) => {
    cancelled.push(new URL(route.request().url()).pathname);
    return route.fulfill({ status: 400, json: { detail: "no", code: "x" } });
  });
  await page.goto("/download");
  await expect(page.getByText("Running now")).toBeVisible();
  await expect(page.getByText("Waiting 1", { exact: true })).toHaveCount(0);

  const toggle = page.getByRole("button", { name: /^Up next/ });
  await expect(toggle).toContainText("1,200");
  await toggle.click();
  const list = page.getByRole("list", { name: "Up next" });
  await expect(list.getByText("Waiting 1", { exact: true })).toBeVisible();

  // It scrolls inside its own box, all the way to the last one.
  const last = list.getByText("Waiting 1200", { exact: true });
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport();
  expect((await list.boundingBox())!.height).toBeLessThan(500);

  // A row can be cancelled without opening it.
  await list.getByRole("button", { name: "Cancel Waiting 1200" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel download" })
    .click();
  await expect.poll(() => cancelled).toEqual(["/api/downloads/6200/cancel"]);

  await toggle.click();
  await expect(list).toHaveCount(0);
});

test("a waiting download opened from Up next keeps its edits", async ({
  page,
}) => {
  await stubQueue(page, 11);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  const toggle = page.getByRole("button", { name: /^Up next/ });
  await toggle.click();
  const list = page.getByRole("list", { name: "Up next" });
  await list
    .getByRole("button", { name: "Edit Waiting 1", exact: true })
    .click();

  // It is a full card above the list now, with the keyboard focus on it.
  const card = page.getByRole("group", { name: "Waiting 1", exact: true });
  await expect(card).toBeFocused();
  await expect(
    card.getByRole("button", { name: "Download resolution" })
  ).toBeVisible();
  await expect(list.getByText("Waiting 1", { exact: true })).toHaveCount(0);
  await card.getByRole("button", { name: "Add note" }).click();
  const note = page.getByRole("textbox", { name: "Note" });
  await note.fill("Half-written");

  // Another row opens beside it, and goes back to the list.
  await list
    .getByRole("button", { name: "Edit Waiting 2", exact: true })
    .click();
  const second = page.getByRole("group", { name: "Waiting 2", exact: true });
  await second.getByRole("button", { name: "Back to Up next" }).click();
  await expect(second).toHaveCount(0);
  await expect(toggle).toBeFocused();
  await expect(list.getByText("Waiting 2", { exact: true })).toBeVisible();

  // The download starts, which also leaves too few waiting to fold.
  frames = [{ job_id: 5001, status: "downloading", progress: 5 }];
  await expect(toggle).toHaveCount(0);
  await expect(note).toHaveValue("Half-written");
});

test("waiting downloads are reordered by dragging or sent to the top", async ({
  page,
}) => {
  await stubQueue(page, 11);
  const moves: unknown[] = [];
  let refuse = false;
  await page.route(/\/api\/downloads\/\d+\/move$/, (route) => {
    const id = Number(
      route
        .request()
        .url()
        .match(/(\d+)\/move$/)![1]
    );
    moves.push([id, route.request().postDataJSON().after_id]);
    return refuse
      ? route.fulfill({
          status: 409,
          json: { detail: "The queue has changed", code: "queue_changed" },
        })
      : route.fulfill({ json: { id } });
  });
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const list = page.getByRole("list", { name: "Up next" });
  const rows = list.getByRole("button", { name: /^Edit/ });
  const names = async () =>
    (await rows.evaluateAll((els) => els.map((el) => el.ariaLabel)))
      .slice(0, 4)
      .map((name) => Number(name!.replace("Edit Waiting ", "")));
  expect(await names()).toEqual([1, 2, 3, 4]);

  await list
    .getByRole("button", { name: "Download Waiting 9 next", exact: true })
    .click();
  await expect.poll(names).toEqual([9, 1, 2, 3]);
  // The first one is next already.
  await expect(
    list.getByRole("button", { name: "Download Waiting 9 next", exact: true })
  ).toBeHidden();

  // Synthetic drag events, as in playlist-management.spec.ts.
  const drag = async (from: number, to: number) => {
    const dataTransfer = await page.evaluateHandle(() => new DataTransfer());
    const items = list.getByRole("listitem");
    const handle = items.nth(from).getByTitle("Drag to reorder downloads");
    await handle.dispatchEvent("dragstart", { dataTransfer });
    await items.nth(to).dispatchEvent("dragover", { dataTransfer });
    await items.nth(to).dispatchEvent("drop", { dataTransfer });
    await handle.dispatchEvent("dragend", { dataTransfer });
  };
  await drag(0, 2);
  await expect.poll(names).toEqual([1, 2, 9, 3]);
  await drag(3, 1);
  await expect.poll(names).toEqual([1, 3, 2, 9]);
  expect(moves).toEqual([
    [5009, null],
    [5009, 5002],
    [5003, 5001],
  ]);

  // Refused (it started meanwhile, say): back to the server's order.
  refuse = true;
  await drag(1, 0);
  await expect(page.getByText(/The queue has changed/)).toBeVisible();
  await expect.poll(names).toEqual([1, 2, 3, 4]);
});

test("a card of a short queue can be sent to the top", async ({ page }) => {
  await stubQueue(page, 3);
  await page.route(/\/api\/downloads\/\d+\/move$/, (route) =>
    route.fulfill({ json: {} })
  );
  await page.goto("/download");
  const next = page.getByRole("button", { name: "Download next" });
  // Not on the running one, nor on the one that is next already.
  await expect(next).toHaveCount(2);
  await next.last().click();
  await expect(
    page.getByRole("group", { name: /^(Running|Waiting)/ }).nth(1)
  ).toHaveAccessibleName("Waiting 3");
});
