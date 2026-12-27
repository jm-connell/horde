import type { Page } from "@playwright/test";
import { expect, streamQueueEvents, test } from "./fixtures";

const CHANNEL = "https://www.youtube.com/@Northwind";
const PLAYLIST = "https://www.youtube.com/playlist?list=PLnorthwind";
const FIELD = "Video, playlist or channel URL (YouTube, etc.)";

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

/** What a pasted link offers, by the first word or two of each option. */
const option = (page: Page, name: RegExp) =>
  page.getByRole("group", { name: /action$/ }).getByRole("button", { name });

test("a playlist and a channel are not talked about in the same words", async ({
  page,
}) => {
  await stubChannel(page, 3);
  await page.goto("/download");
  const field = page.getByPlaceholder(FIELD);
  await field.fill(PLAYLIST);
  const playlist = page.getByRole("group", { name: "Playlist action" });
  await expect(playlist).toContainText("Sync with the YouTube playlist");
  await expect(option(page, /^Download as playlist/)).toHaveAttribute(
    "aria-pressed",
    "true"
  );

  await field.fill(CHANNEL);
  const channel = page.getByRole("group", { name: "Channel action" });
  await expect(channel).toContainText("download its new uploads");
  await expect(channel).not.toContainText("YouTube playlist");
  await expect(option(page, /^Download videos/)).toHaveAttribute(
    "aria-pressed",
    "true"
  );
  await expect(page.getByLabel("Playlist name")).toHaveCount(0);
});

/** Record what subscribing to the channel asks of the server. */
async function recordSubscribe(page: Page, autodownload = false) {
  const sent: { follow: unknown[]; downloads: Record<string, unknown>[] } = {
    follow: [],
    downloads: [],
  };
  await page.route(/\/api\/follows$/, (route) => {
    if (route.request().method() !== "PUT") return route.fallback();
    sent.follow.push(route.request().postDataJSON());
    return route.fulfill({
      json: {
        channel_url: "https://youtube.com/@northwind",
        channel_name: "Northwind",
        source: "manual",
        created_at: "2026-01-01T00:00:00Z",
      },
    });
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

test("subscribing to a channel follows it and leaves old videos alone", async ({
  page,
}) => {
  // Its videos need not be read for that.
  await stubChannel(page, 3);
  await page.route(/\/api\/playlists\/preview\?/, () => {});
  const { imports, bulk } = await recordImports(page);
  const sent = await recordSubscribe(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await option(page, /^Subscribe/).click();
  await expect(page.getByText(/few minutes/)).toHaveCount(0);
  await expect(
    page.getByRole("switch", { name: "Download new uploads" })
  ).toBeChecked();
  await page.getByRole("button", { name: "Quality" }).click();
  await page.getByRole("option", { name: /720p/ }).click();
  await page.getByRole("button", { name: "Subscribe to Northwind" }).click();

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

test("subscribing keeps the automatic downloads a channel already has", async ({
  page,
}) => {
  await stubChannel(page, 3);
  const sent = await recordSubscribe(page, true);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await option(page, /^Subscribe/).click();
  await page.getByRole("button", { name: "Subscribe to Northwind" }).click();
  await expect(page.getByText(/^Subscribed to Northwind/)).toBeVisible();
  expect(sent.follow).toHaveLength(1);
  // Somebody set those up, for everyone: not replaced by this page's choice.
  expect(sent.downloads).toEqual([]);
});

test("the Playlists page sends a channel link to Subscriptions", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByPlaceholder("YouTube playlist URL").fill(CHANNEL);
  await expect(page.getByText(/That is a channel/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Subscribe" })).toBeDisabled();
  await page.getByPlaceholder("YouTube playlist URL").fill(PLAYLIST);
  await expect(page.getByText(/That is a channel/)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Subscribe" })).toBeEnabled();
});

test("a large channel asks before it queues every video", async ({ page }) => {
  await stubChannel(page, 1201);
  const { imports, bulk } = await recordImports(page);
  await page.goto("/download");
  await page.getByPlaceholder(FIELD).fill(CHANNEL);
  await option(page, /^Download as playlist/).click();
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
  await page.getByPlaceholder("YouTube playlist URL").fill(PLAYLIST);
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

/**
 * The queue as one running download (id 5000) and `waiting` queued ones behind
 * it, in the order of `ids`, which a test can change like another user would.
 */
async function stubQueue(
  page: Page,
  waiting: number,
  unready = new Set<number>(),
  { nameless = false } = {}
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
      title:
        id === 5000
          ? "Running now"
          : nameless && unready.has(id)
            ? null
            : `Waiting ${id - 5000}`,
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
  await page.getByRole("button", { name: /^Download videos/ }).click();
  await page
    .getByRole("button", { name: "Download 2500 videos", exact: true })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Download 2,500 videos" })
    .click();
  await expect(page.getByText("No new downloads.")).toBeVisible();
  expect(batches).toBe(2);
});

test("every waiting video has its title; the details come in slowly", async ({
  page,
}) => {
  // The first 25 of 209 have been looked up.
  const unready = new Set(Array.from({ length: 184 }, (_, i) => 5026 + i));
  await stubQueue(page, 209, unready);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const rows = page
    .getByRole("list", { name: "Up next" })
    .getByRole("listitem");
  await expect(rows).toHaveCount(209);
  await expect(rows.last()).toContainText("Waiting 209");
  await expect(rows.nth(24)).toContainText("1080p");
  await expect(rows.nth(25)).not.toContainText("1080p");
  await expect(
    page.getByText("Loading details for 184 more videos…")
  ).toBeVisible();

  frames = [{ job_id: 5026, quality_preset: "1080p", looked_up: true }];
  await expect(rows.nth(25)).toContainText("1080p");
  await expect(
    page.getByText("Loading details for 183 more videos…")
  ).toBeVisible();
});

test("videos without a title pop in as they load, or all at once", async ({
  page,
}) => {
  const unready = new Set(Array.from({ length: 184 }, (_, i) => 5026 + i));
  await stubQueue(page, 209, unready, { nameless: true });
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  await page.getByRole("button", { name: /^Up next/ }).click();
  const rows = page
    .getByRole("list", { name: "Up next" })
    .getByRole("listitem");
  await expect(rows).toHaveCount(25);
  await expect(page.getByText("184 more videos loading…")).toBeVisible();

  frames = [{ job_id: 5026, title: "Waiting 26", looked_up: true }];
  await expect(rows).toHaveCount(26);
  await expect(rows.last()).toContainText("Waiting 26");
  await expect(page.getByText("183 more videos loading…")).toBeVisible();

  await page.getByRole("button", { name: "Show all" }).click();
  await expect(rows).toHaveCount(209);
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
