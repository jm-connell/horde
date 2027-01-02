import type { Page } from "@playwright/test";
import { expect, streamQueueEvents, test } from "./fixtures";

const CHANNEL = "https://www.youtube.com/@Northwind";
const PLAYLIST = "https://www.youtube.com/playlist?list=PLnorthwind";
const FIELD =
  "YouTube link, playlist, channel, etc. (accepts comma-separated links)";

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
        entry_count: null,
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

test("a small channel is downloaded without asking", async ({ page }) => {
  await stubChannel(page, 100);
  const { imports, bulk } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page.getByRole("button", { name: "Download 100 videos" }).click();
  await expect(page.getByText("No new downloads — 1 skipped.")).toBeVisible();
  // Plain videos: the library sorts them by channel already.
  expect(bulk.map((urls) => urls.length)).toEqual([100]);
  expect(imports).toEqual([]);
});

test("a playlist offers actions, a channel its videos", async ({ page }) => {
  await stubChannel(page, 3);
  await recordSubscribe(page);
  await page.goto("/download");
  const field = page.getByPlaceholder(FIELD);
  await field.fill(PLAYLIST);
  await expect(page.getByText("Playlist action")).toBeVisible();
  await expect(page.getByLabel("Playlist name")).toHaveValue("Northwind");

  await field.fill(CHANNEL);
  await expect(page.getByText("Videos from Northwind")).toBeVisible();
  await expect(page.getByText("3 of 3 selected")).toBeVisible();
  await expect(page.getByText("Playlist action")).toHaveCount(0);
  await expect(page.getByLabel("Playlist name")).toHaveCount(0);
});

/** Record what subscribing to the channel asks of the server. */
async function recordSubscribe(
  page: Page,
  { autodownload = false, subscribed = false } = {}
) {
  const sent: { follow: unknown[]; downloads: Record<string, unknown>[] } = {
    follow: [],
    downloads: [],
  };
  const row = {
    channel_url: "https://youtube.com/@northwind",
    channel_name: "Northwind",
    source: "manual",
    created_at: "2026-01-01T00:00:00Z",
    hide_live: false,
  };
  await page.route(/\/api\/follows$/, (route) => {
    if (route.request().method() !== "PUT") {
      return route.fulfill({
        json: { items: subscribed ? [row] : [], next_cursor: null },
      });
    }
    sent.follow.push(route.request().postDataJSON());
    return route.fulfill({ json: row });
  });
  await page.route(/\/api\/channels\/autodownload/, (route) => {
    if (route.request().method() === "PUT") {
      sent.downloads.push(route.request().postDataJSON());
    }
    return route.fulfill({
      json: { enabled: autodownload, previous_mode: "all" },
    });
  });
  return sent;
}

const BATCH_QUALITY = "Max resolution for selected videos";
const UPLOADS_QUALITY = "Quality of new uploads";
const subscribeSwitch = (page: Page) =>
  page.getByRole("switch", { name: "Subscribe", exact: true });
const newUploadsSwitch = (page: Page) =>
  page.getByRole("switch", { name: "Download new uploads", exact: true });

test("a channel can be subscribed to without its old videos", async ({
  page,
}) => {
  // Its videos need not be read for that.
  await stubChannel(page, 3);
  await page.route(/\/api\/playlists\/preview\?/, () => {});
  const { imports, bulk } = await recordImports(page);
  const sent = await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await subscribeSwitch(page).click();
  await expect(page.getByRole("button", { name: UPLOADS_QUALITY })).toHaveCount(
    0
  );
  await newUploadsSwitch(page).click();
  // Nothing is ticked: the only quality is that of the new uploads.
  await expect(
    page.getByRole("button", { name: BATCH_QUALITY })
  ).not.toBeInViewport();
  await page.getByRole("button", { name: `${UPLOADS_QUALITY}: 1080p` }).click();
  await page.getByRole("option", { name: /720p/ }).click();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();

  await expect(
    page.getByText(
      "Subscribed to Northwind; new uploads will download by themselves"
    )
  ).toBeVisible();
  await expect(page.getByPlaceholder(FIELD)).toHaveValue("");
  expect(sent.follow).toHaveLength(1);
  expect(sent.downloads).toHaveLength(1);
  expect(sent.downloads[0]).toMatchObject({
    enabled: true,
    previous_mode: "none",
    quality_preset: "720p",
  });
  expect([...imports, ...bulk]).toEqual([]);
});

test("subscribing to a channel downloads nothing", async ({ page }) => {
  await stubChannel(page, 3);
  const { imports, bulk } = await recordImports(page);
  const sent = await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(subscribeSwitch(page)).not.toBeChecked();
  await expect(newUploadsSwitch(page)).not.toBeChecked();
  await subscribeSwitch(page).click();
  await expect(newUploadsSwitch(page)).not.toBeChecked();
  // The videos that came ticked are not part of it.
  await expect(page.getByText("0 of 3 selected")).toBeVisible();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();

  await expect(
    page.getByText("Subscribed to Northwind", { exact: true })
  ).toBeVisible();
  expect(sent.follow).toHaveLength(1);
  expect([...sent.downloads, ...imports, ...bulk]).toEqual([]);
});

test("a channel's new uploads can be downloaded without subscribing", async ({
  page,
}) => {
  await stubChannel(page, 3);
  const { imports, bulk } = await recordImports(page);
  const sent = await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await newUploadsSwitch(page).click();
  await expect(subscribeSwitch(page)).not.toBeChecked();
  // The videos that came ticked are not part of it.
  await expect(page.getByText("0 of 3 selected")).toBeVisible();
  await page
    .getByRole("button", { name: "Download new uploads", exact: true })
    .click();

  await expect(
    page.getByText("New uploads of Northwind will download by themselves")
  ).toBeVisible();
  expect(sent.downloads).toHaveLength(1);
  expect(sent.downloads[0]).toMatchObject({
    enabled: true,
    previous_mode: "none",
  });
  expect([...sent.follow, ...imports, ...bulk]).toEqual([]);
});

test("a channel's videos and its new uploads go in one step", async ({
  page,
}) => {
  await stubChannel(page, 3);
  const { bulk } = await recordImports(page);
  const sent = await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await subscribeSwitch(page).click();
  await newUploadsSwitch(page).click();
  await page.getByRole("button", { name: "Select all" }).click();
  await page
    .getByRole("button", { name: "Download 3 videos and subscribe" })
    .click();
  await expect(page.getByText("No new downloads — 1 skipped.")).toBeVisible();
  expect(sent.follow).toHaveLength(1);
  expect(sent.downloads).toHaveLength(1);
  expect(bulk.map((urls) => urls.length)).toEqual([3]);
});

test("a channel whose new uploads are downloaded already says so", async ({
  page,
}) => {
  await stubChannel(page, 3);
  const { bulk } = await recordImports(page);
  const sent = await recordSubscribe(page, { autodownload: true });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(
    page.getByText("New uploads of this channel are downloaded already.")
  ).toBeVisible();
  await expect(newUploadsSwitch(page)).toHaveCount(0);

  // Subscribing is still on offer, and leaves the downloads as they are.
  await subscribeSwitch(page).click();
  // The videos that came ticked are not part of it.
  await expect(page.getByText("0 of 3 selected")).toBeVisible();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  await expect(
    page.getByText("Subscribed to Northwind", { exact: true })
  ).toBeVisible();
  expect(sent.follow).toHaveLength(1);
  expect([...sent.downloads, ...bulk]).toEqual([]);
});

test("a channel you subscribe to only offers its new uploads", async ({
  page,
}) => {
  await stubChannel(page, 3);
  await recordImports(page);
  const sent = await recordSubscribe(page, { subscribed: true });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(
    page.getByText("You subscribe to this channel already.")
  ).toBeVisible();
  await expect(subscribeSwitch(page)).toHaveCount(0);
  await newUploadsSwitch(page).click();
  await page.getByRole("button", { name: "Select all" }).click();
  await page.getByRole("button", { name: "Download 3 videos" }).click();
  await expect(page.getByText("No new downloads — 1 skipped.")).toBeVisible();
  expect(sent.downloads).toHaveLength(1);
  expect(sent.follow).toEqual([]);
});

test("without the subscriptions permission only downloads are offered", async ({
  page,
}) => {
  await page.route(/\/api\/auth\/state$/, async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    json.user.is_admin = false;
    json.user.permissions = ["download"];
    return route.fulfill({ response, json });
  });
  await stubChannel(page, 3);
  await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(newUploadsSwitch(page)).toBeVisible();
  await expect(subscribeSwitch(page)).toHaveCount(0);
});

test("the box on Playlists takes a name or a link", async ({ page }) => {
  await stubChannel(page, 3);
  await page.goto("/playlists");
  const field = page.getByPlaceholder("New playlist name or YouTube link");
  const create = page.getByRole("button", { name: "Create" });
  const subscribe = page.getByRole("button", { name: "Subscribe" });
  const quality = page.getByRole("button", { name: "Max resolution" });
  await field.fill("Weekend mix");
  await expect(create).toBeEnabled();
  await expect(quality).not.toBeInViewport(); // folded away

  await field.fill(PLAYLIST);
  await expect(subscribe).toBeEnabled();
  await expect(create).toHaveCount(0);
  await expect(quality).toBeInViewport();

  // What belongs on the Download page is offered to go there.
  await field.fill(CHANNEL);
  const popup = page.getByRole("status").filter({ hasText: "Download" });
  await expect(popup).toContainText("Download Northwind?");
  await expect(create).toBeDisabled();
  await popup.getByRole("button", { name: "Dismiss" }).click();
  await expect(popup).toHaveCount(0);
  await field.fill("https://youtu.be/dQw4w9WgXcQ");
  await expect(popup).toContainText("Download this video?");
  // Over the playlists under it, not behind them.
  await popup.getByRole("link", { name: "Downloads" }).click({ trial: true });
  await field.fill(CHANNEL);
  await popup.getByRole("link", { name: "Downloads" }).click();
  await expect(page.getByPlaceholder(FIELD)).toHaveValue(CHANNEL);
  await expect(page.getByText("Videos from Northwind")).toBeVisible();
});

test("a large channel asks before it queues every video", async ({ page }) => {
  await stubChannel(page, 1201);
  const { imports, bulk } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(PLAYLIST);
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
  await page
    .getByRole("button", { name: "Download 1201 videos", exact: true })
    .click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect(page.getByText("No new downloads — 2 skipped.")).toBeVisible();
  expect(bulk.map((urls) => urls.length)).toEqual([1000, 201]);
});

test("subscribing to a large playlist on Playlists asks first", async ({
  page,
}) => {
  await stubChannel(page, 1201);
  const { imports } = await recordImports(page);
  await page.goto("/playlists");
  await page
    .getByPlaceholder("New playlist name or YouTube link")
    .fill(PLAYLIST);
  const subscribe = page.getByRole("button", { name: "Subscribe" });
  await subscribe.click();
  const dialog = page.getByRole("dialog", { name: "Download 1,201 videos?" });
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(subscribe).toBeEnabled();
  expect(imports).toEqual([]);

  await subscribe.click();
  await dialog.getByRole("button", { name: "Download 1,201 videos" }).click();
  await expect.poll(() => imports.length).toBe(1);
  expect(imports[0]).toMatchObject({ url: PLAYLIST, subscribe: true });
});

test("a list that takes long is asked for again until it is there", async ({
  page,
}) => {
  await stubChannel(page, 3);
  let asked = 0;
  await page.route(/\/api\/playlists\/preview\?/, async (route) => {
    asked += 1;
    if (asked === 4) return route.fallback();
    // The server answers after a while that it is still reading.
    await new Promise((resolve) => setTimeout(resolve, 300));
    return route.fulfill({ json: { entries: [], reading: true } });
  });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(page.getByText(/can take a few minutes/)).toBeVisible();
  // Not before it is known what would be queued.
  await expect(
    page.getByRole("button", { name: "Download videos", exact: true })
  ).toBeDisabled();
  await expect(
    page.getByRole("button", { name: "Download 3 videos" })
  ).toBeEnabled();
  expect(asked).toBe(4);
});

test("a list that cannot be read says why", async ({ page }) => {
  await stubChannel(page, 3);
  await page.route(/\/api\/playlists\/preview\?/, (route) =>
    route.fulfill({
      status: 400,
      json: { detail: "Could not read playlist: gone", code: "bad_request" },
    })
  );
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(PLAYLIST);
  await expect(page.getByText("Could not read playlist: gone")).toBeVisible();
  await page
    .getByRole("button", { name: /^Subscribe/ })
    .first()
    .click();
  await expect(
    page.getByRole("button", { name: "Subscribe", exact: true })
  ).toBeDisabled();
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

/**
 * The queue as one running download (id 5000) and `waiting` queued ones behind
 * it, in the order of `ids`, which a test can change like another user would.
 */
async function stubQueue(
  page: Page,
  waiting: number,
  unready = new Set<number>()
) {
  const ids = Array.from({ length: waiting + 1 }, (_, i) => 5000 + i);
  const seeded = await page.request.get("/api/downloads");
  const jobs = (await seeded.json()) as Record<string, unknown>[];
  const seed = jobs.find((job) => job.status === "queued")!;
  await page.route(/\/api\/downloads$/, (route) => {
    const list = ids.map((id, i) => ({
      ...seed,
      id,
      queue_rank: 5000 + i,
      status: id === 5000 ? "downloading" : "queued",
      looked_up: !unready.has(id),
      quality_preset: unready.has(id) ? "best" : "1080p",
      available_presets: [],
      view_count: 12_000,
      duration_sec: 600,
      title: id === 5000 ? "Running now" : `Waiting ${id - 5000}`,
    }));
    return route.fulfill({ json: list });
  });
  return ids;
}

/** Apply moves to `ids` as the server does; returns what was asked. */
async function stubMoves(page: Page, ids: number[], wait = async () => {}) {
  const moves: [number, number | null][] = [];
  await page.route(/\/api\/downloads\/\d+\/move$/, async (route) => {
    const id = Number(
      route
        .request()
        .url()
        .match(/(\d+)\/move$/)![1]
    );
    const after = route.request().postDataJSON().after_id as number | null;
    moves.push([id, after]);
    await wait();
    ids.splice(ids.indexOf(id), 1);
    ids.splice(ids.indexOf(after ?? 5000) + 1, 0, id);
    return route.fulfill({ json: { id } });
  });
  return moves;
}

/** Numbers of the first waiting downloads, as Up next lists them. */
async function upNext(page: Page) {
  const labels = await page
    .getByRole("list", { name: "Up next" })
    .getByRole("button", { name: /^Edit/ })
    .evaluateAll((els) => els.map((el) => el.ariaLabel));
  return labels
    .slice(0, 4)
    .map((name) => Number(name!.replace("Edit Waiting ", "")));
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
  const ids = await stubQueue(page, 11);
  const moves = await stubMoves(page, ids);
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const list = page.getByRole("list", { name: "Up next" });
  const next = (n: number) =>
    list.getByRole("button", { name: `Download Waiting ${n} next` });
  await expect.poll(() => upNext(page)).toEqual([1, 2, 3, 4]);

  await next(9).click();
  await expect.poll(() => upNext(page)).toEqual([9, 1, 2, 3]);
  // The first one is next already; the keyboard goes on where it was.
  await expect(next(9)).toBeHidden();
  await expect(next(10)).toBeFocused();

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
  await expect.poll(() => upNext(page)).toEqual([1, 2, 9, 3]);
  await drag(3, 1);
  await expect.poll(() => upNext(page)).toEqual([1, 3, 2, 9]);
  expect(moves).toEqual([
    [5009, null],
    [5009, 5002],
    [5003, 5001],
  ]);

  // Refused (it started meanwhile, say): back to the server's order.
  await page.route(/\/api\/downloads\/\d+\/move$/, (route) =>
    route.fulfill({
      status: 409,
      json: { detail: "The queue has changed", code: "queue_changed" },
    })
  );
  await drag(1, 0);
  await expect(page.getByText(/The queue has changed/)).toBeVisible();
  await expect.poll(() => upNext(page)).toEqual([1, 3, 2, 9]);
});

test("quick moves are applied in order, on top of other people's", async ({
  page,
}) => {
  const ids = await stubQueue(page, 11);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  const moves = await stubMoves(page, ids, () => held);
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const next = (n: number) =>
    page.getByRole("button", { name: `Download Waiting ${n} next` });
  await next(3).click();
  await next(4).click();
  await expect.poll(() => upNext(page)).toEqual([4, 3, 1, 2]);
  // The second waits for the first, so the server gets them in this order.
  expect(moves).toEqual([[5003, null]]);

  // Somebody else puts 8 first meanwhile.
  ids.splice(1, 0, ids.splice(ids.indexOf(5008), 1)[0]!);
  release();
  await expect.poll(() => upNext(page)).toEqual([4, 3, 8, 1]);
  expect(moves).toEqual([
    [5003, null],
    [5004, null],
  ]);
});

test("a card of a short queue can be sent to the top", async ({ page }) => {
  await stubMoves(page, await stubQueue(page, 3));
  await page.goto("/download");
  const next = page.getByRole("button", { name: "Download next" });
  // Not on the running one, nor on the one that is next already.
  await expect(next).toHaveCount(2);
  await next.last().click();
  const cards = page.getByRole("group", { name: /^(Running|Waiting)/ });
  await expect(cards.nth(1)).toHaveAccessibleName("Waiting 3");
  await expect(cards.nth(1)).toBeFocused();
});

test("all waiting downloads are cancelled at once, after asking", async ({
  page,
}) => {
  const ids = await stubQueue(page, 1200);
  let cancelled = 0;
  await page.route(/\/api\/downloads\/cancel-waiting$/, (route) => {
    cancelled = ids.length - 1;
    ids.splice(1);
    return route.fulfill({ json: { cancelled } });
  });
  await page.goto("/download");
  const cancelAll = page.getByRole("button", { name: "Cancel all" });
  await cancelAll.click();
  const dialog = page.getByRole("dialog", {
    name: "Cancel 1,200 waiting downloads?",
  });
  await dialog.getByRole("button", { name: "Keep them" }).click();
  await expect(dialog).toHaveCount(0);
  expect(cancelled).toBe(0);

  await cancelAll.click();
  await dialog.getByRole("button", { name: "Cancel all" }).click();
  await expect(page.getByText("Cancelled 1,200 downloads")).toBeVisible();
  await expect(cancelAll).toHaveCount(0);
  await expect(page.getByText("Running now")).toBeVisible();
});

test("another page's Cancel all empties the list here too", async ({
  page,
}) => {
  const ids = await stubQueue(page, 1200);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  const toggle = page.getByRole("button", { name: /^Up next/ });
  await expect(toggle).toContainText("1,200");
  ids.splice(1);
  frames = [{ job_id: 5001, status: "skipped", reason: "queue_cancelled" }];
  await expect(toggle).toHaveCount(0);
  await expect(page.getByText("Running now")).toBeVisible();
});

test("a list read that began before Cancel all does not bring it back", async ({
  page,
}) => {
  const ids = await stubQueue(page, 1200);
  await stubMoves(page, ids);
  await page.goto("/download");
  const toggle = page.getByRole("button", { name: /^Up next/ });
  await toggle.click();
  await expect(toggle).toContainText("1,200");

  // A move reads the list again. That read is slow, and knows the old queue.
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  const seeded = await page.request.get("/api/downloads");
  const seed = (await seeded.json())[0];
  let reads = 0;
  await page.route(/\/api\/downloads$/, async (route) => {
    reads += 1;
    if (reads > 1) return route.fallback();
    const old = ids.map((id) => ({ ...seed, id, status: "queued" }));
    await held;
    return route.fulfill({ json: old }).catch(() => {});
  });
  await page
    .getByRole("button", { name: "Download Waiting 5 next", exact: true })
    .click();
  await expect.poll(() => reads).toBe(1);

  await page.route(/\/api\/downloads\/cancel-waiting$/, (route) => {
    ids.splice(1);
    return route.fulfill({ json: { cancelled: 1200 } });
  });
  await page.getByRole("button", { name: "Cancel all" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel all" })
    .click();
  await expect(page.getByText("Cancelled 1,200 downloads")).toBeVisible();
  release();
  await expect(toggle).toHaveCount(0);
});

test("the batches after a Cancel all are not sent", async ({ page }) => {
  await stubChannel(page, 2500);
  let batches = 0;
  await page.route(/\/api\/downloads\/bulk$/, (route) => {
    batches += 1;
    return route.fulfill({
      json: { jobs: [], skipped: 0, skips: [], cancelled: batches === 2 },
    });
  });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await page
    .getByRole("button", { name: "Download 2500 videos", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Download 2,500 videos" })
    .click();
  // The list goes with the link. Looking for a text while its 2,500 rows are
  // there takes Playwright seconds, on a busy computer more than it may take.
  await expect(page.getByPlaceholder(FIELD)).toHaveValue("");
  await expect(page.getByText("No new downloads.")).toBeVisible();
  expect(batches).toBe(2);
});

test("details of a waiting video are a moving line until they are known", async ({
  page,
}) => {
  // The first 25 of 209 have been looked up.
  const unready = new Set(Array.from({ length: 184 }, (_, i) => 5026 + i));
  await stubQueue(page, 209, unready);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const list = page.getByRole("list", { name: "Up next" });
  const rows = list.getByRole("listitem");
  const pending = (row: number) =>
    rows.nth(row).locator("[data-horde='pending-detail']");
  await expect(rows).toHaveCount(209);
  await expect(rows.last()).toContainText("Waiting 209");
  await expect(rows.nth(24)).toContainText("1080p");
  await expect(pending(24)).toHaveCount(0);
  await expect(pending(25)).toHaveCount(1);
  // One channel: named once, above rows that say what differs.
  await expect(list.getByText("Northwind", { exact: true })).toHaveCount(1);
  await expect(list.getByText("209 videos")).toBeVisible();
  await expect(rows.nth(25)).toContainText("12K views");
  await expect(rows.nth(25)).toContainText("10:00");

  unready.delete(5026);
  frames = [{ job_id: 5026, quality_preset: "1080p", looked_up: true }];
  await expect(rows.nth(25)).toContainText("1080p");
  await expect(pending(25)).toHaveCount(0);
});

test("the resolution of waiting downloads changes for all or for one", async ({
  page,
}) => {
  await stubQueue(page, 11);
  const sent: unknown[] = [];
  await page.route(/\/api\/downloads\/waiting-quality$/, (route) => {
    sent.push(route.request().postDataJSON());
    return route.fulfill({ json: { changed: 11 } });
  });
  await page.route(/\/api\/downloads\/\d+\/quality$/, (route) => {
    sent.push([
      route
        .request()
        .url()
        .match(/(\d+)\/quality$/)![1],
    ]);
    return route.fulfill({ status: 409, json: { detail: "no", code: "x" } });
  });
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  await page
    .getByRole("combobox", { name: "Max resolution of all waiting" })
    .click();
  await page.getByRole("option", { name: "720p" }).click();
  await expect(
    page.getByText("Changed the resolution of 11 downloads")
  ).toBeVisible();
  await expect(page.getByRole("option")).toHaveCount(0);

  await page
    .getByRole("button", { name: "Max resolution of Waiting 3: 1080p" })
    .click();
  // The menu is open at once, and the row has not opened under it.
  await page.getByRole("option", { name: "480p" }).click();
  await expect.poll(() => sent).toEqual([{ quality_preset: "720p" }, ["5003"]]);
  await expect(page.getByRole("group", { name: "Waiting 3" })).toHaveCount(0);
});

test("the keys only move through a resolution menu of waiting downloads; Enter picks", async ({
  page,
}) => {
  await stubQueue(page, 11);
  const sent: string[] = [];
  await page.route(/\/api\/downloads\/waiting-quality$/, (route) => {
    sent.push(`all ${route.request().postDataJSON().quality_preset}`);
    return route.fulfill({ json: { changed: 11 } });
  });
  await page.route(/\/api\/downloads\/\d+\/quality$/, (route) => {
    sent.push(`one ${route.request().postDataJSON().quality_preset}`);
    return route.fulfill({ status: 409, json: { detail: "no", code: "x" } });
  });
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();

  // Every waiting download changes on a pick, so moving must not be one.
  const all = page.getByRole("combobox", {
    name: "Max resolution of all waiting",
  });
  const highlighted = (menu: typeof all) =>
    menu.evaluate(
      (el) =>
        document.getElementById(el.getAttribute("aria-activedescendant") ?? "")
          ?.textContent ?? null
    );
  await all.focus();
  await page.keyboard.press("7");
  await page.keyboard.press("End");
  await page.waitForTimeout(200);
  expect(sent).toEqual([]);
  await expect(all).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("ArrowDown");
  await expect(all).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("7");
  await expect.poll(() => highlighted(all)).toBe("720p");
  await page.keyboard.press("End");
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowDown");
  await expect.poll(() => highlighted(all)).toBe("4K");
  await page.keyboard.press("Escape");
  await expect(all).toHaveAttribute("aria-expanded", "false");
  // Opened again, nothing is highlighted: a second Enter closes it.
  await page.keyboard.press("Enter");
  await expect(all).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Enter");
  await expect(all).toHaveAttribute("aria-expanded", "false");
  await page.waitForTimeout(200);
  expect(sent).toEqual([]);
  await page.keyboard.press("Enter");
  await expect(all).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("7");
  await page.keyboard.press("Enter");
  await expect.poll(() => sent).toEqual(["all 720p"]);

  // One row's picker goes away on a pick; the arrows get past its neighbour.
  await page
    .getByRole("button", { name: "Max resolution of Waiting 3: 1080p" })
    .click();
  const one = page.getByRole("combobox", { name: "Max resolution: 1080p" });
  await expect(one).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect.poll(() => highlighted(one)).toBe("480p");
  expect(sent).toEqual(["all 720p"]);
  await page.keyboard.press("Enter");
  await expect.poll(() => sent).toEqual(["all 720p", "one 480p"]);
});

test("sizes are only looked up for a short list", async ({ page }) => {
  let asked = 0;
  await stubChannel(page, 200);
  await page.route(/\/api\/playlists\/estimate$/, (route) => {
    asked += 1;
    return route.fulfill({ json: { sizes: {} } });
  });
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await expect(
    page.getByRole("button", { name: "Download 200 videos" })
  ).toBeEnabled();
  await page.waitForTimeout(300);
  expect(asked).toBe(0);
});
