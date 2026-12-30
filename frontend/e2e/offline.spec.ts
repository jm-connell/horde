import { devices } from "@playwright/test";
import { expect, saveToDevice, test } from "./fixtures";

const TITLE = "Harbor Lights";

function trackConsole(page: import("@playwright/test").Page) {
  const logs: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" || m.type() === "warning")
      logs.push(`[${m.type()}] ${m.text()}`);
  });
  page.on("pageerror", (e) => logs.push(`[pageerror] ${e.message}`));
  return logs;
}

test("service worker registers, controls the page, and ping works", async ({
  page,
  request,
}) => {
  const logs = trackConsole(page);
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect
    .poll(() => page.evaluate(() => !!navigator.serviceWorker.controller), {
      message: `no SW controller. console: ${logs.join(" | ")}`,
    })
    .toBe(true);

  const sw = await request.get("/sw.js");
  expect(sw.status()).toBe(200);
  expect(sw.headers()["content-type"]).toMatch(/javascript/);

  const ping = await request.get("/api/ping");
  expect(ping.ok()).toBe(true);
  expect(await ping.json()).toMatchObject({ ok: true });
});

test("a new service worker waits for consent and activates from the update toast", async ({
  page,
}) => {
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect
    .poll(() => page.evaluate(() => !!navigator.serviceWorker.controller))
    .toBe(true);
  const activeBefore = await page.evaluate(
    async () =>
      (await navigator.serviceWorker.getRegistration())!.active!.scriptURL
  );

  // Registering the worker under a new script URL is how the browser sees a
  // new release without needing a different build of sw.js.
  await page.evaluate(async () => {
    await navigator.serviceWorker.register("/sw.js?e2e-release=2", {
      scope: "/",
      updateViaCache: "none",
    });
  });

  const toast = page.locator("[data-horde='toast']", {
    hasText: "Update available",
  });
  await expect(toast).toBeVisible();
  // The new worker is installed but must not have taken over by itself.
  const state = await page.evaluate(async () => {
    const reg = (await navigator.serviceWorker.getRegistration())!;
    return {
      waiting: reg.waiting?.state,
      active: reg.active?.scriptURL,
      installing: !!reg.installing,
    };
  });
  expect(state.waiting).toBe("installed");
  expect(state.active).toBe(activeBefore);

  const reloaded = page.waitForEvent("load");
  await toast.getByRole("button", { name: "Reload" }).click();
  await reloaded;
  await expect
    .poll(() =>
      page.evaluate(
        async () =>
          (await navigator.serviceWorker.getRegistration())!.active?.scriptURL
      )
    )
    .toContain("e2e-release=2");
  await expect(
    page.getByRole("heading", { name: "Home", level: 1 })
  ).toBeVisible();
});

// Safari asks for a whole file by its size (`bytes=0-<last>`) where Chrome
// leaves the end open. Building that answer in one go loaded every chunk of a
// long video into the worker, which never answered on an iPhone.
test("a large saved copy is served in parts, however much is asked for", async ({
  page,
}) => {
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect
    .poll(() => page.evaluate(() => !!navigator.serviceWorker.controller))
    .toBe(true);

  const MB = 1024 * 1024;
  const result = await page.evaluate(async (mb) => {
    const videoId = 987_654;
    const chunkSize = 4 * mb;
    const totalBytes = 5 * chunkSize + 123;
    const media = await caches.open("horde-offline-media-v1");
    for (let i = 0; i * chunkSize < totalBytes; i++) {
      const size = Math.min(chunkSize, totalBytes - i * chunkSize);
      // Every byte of a chunk is its number, to check the parts line up.
      await media.put(
        `/__offline__/chunk/${videoId}/${i}`,
        new Response(new Uint8Array(size).fill(i))
      );
    }
    const db = await new Promise<IDBDatabase>((resolve, reject) => {
      const open = indexedDB.open("horde-offline");
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => reject(open.error);
    });
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction("items", "readwrite");
      tx.objectStore("items").put({
        videoId,
        status: "complete",
        totalBytes,
        chunkSize,
        contentType: "video/mp4",
      });
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();

    const parts: { status: number; range: string | null; bytes: number }[] = [];
    let at = 0;
    let misplaced = 0;
    while (at < totalBytes && parts.length < 20) {
      const resp = await fetch(`/api/videos/${videoId}/stream`, {
        headers: { Range: `bytes=${at}-${totalBytes - 1}` },
      });
      const body = new Uint8Array(await resp.arrayBuffer());
      parts.push({
        status: resp.status,
        range: resp.headers.get("Content-Range"),
        bytes: body.length,
      });
      for (const [i, value] of body.entries())
        if (value !== Math.floor((at + i) / chunkSize)) misplaced += 1;
      if (body.length === 0) break;
      at += body.length;
    }
    return { totalBytes, at, misplaced, parts };
  }, MB);

  const { totalBytes } = result;
  expect(result.parts).toEqual([
    {
      status: 206,
      range: `bytes 0-${8 * MB - 1}/${totalBytes}`,
      bytes: 8 * MB,
    },
    {
      status: 206,
      range: `bytes ${8 * MB}-${16 * MB - 1}/${totalBytes}`,
      bytes: 8 * MB,
    },
    {
      status: 206,
      range: `bytes ${16 * MB}-${totalBytes - 1}/${totalBytes}`,
      bytes: totalBytes - 16 * MB,
    },
  ]);
  expect(result.at).toBe(totalBytes);
  expect(result.misplaced).toBe(0);
});

// Every failed load used to read "Video not found", also after the connection
// was back.
test("offline, a video that is not saved here says so and loads once connected", async ({
  page,
  context,
}) => {
  const { items } = await (await page.request.get("/api/videos")).json();
  const { id } = items.find((v: { title: string }) => v.title === TITLE);
  await page.goto("/");
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect
    .poll(() => page.evaluate(() => !!navigator.serviceWorker.controller))
    .toBe(true);

  await context.setOffline(true);
  await page.goto(`/watch/${id}`);
  await expect(
    page.getByText("You’re offline, and this video isn’t saved on this device.")
  ).toBeVisible();
  await expect(page.getByText("Video not found")).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Offline videos" })
  ).toHaveAttribute("href", "/offline");

  await context.setOffline(false);
  await expect(
    page.getByRole("heading", { name: TITLE, level: 1 })
  ).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("video")).toHaveCount(1);
});

test.describe("offline downloads (mobile)", () => {
  test.use({
    viewport: { width: 390, height: 844 },
    userAgent: devices["Pixel 7"].userAgent,
    isMobile: true,
    hasTouch: true,
  });

  test("download, play offline, offline home, reconnect, remove", async ({
    page,
    context,
    request,
  }) => {
    test.setTimeout(120_000);
    const logs = trackConsole(page);

    // Find the seeded video id and its real streamed size.
    const list = await request.get("/api/videos?limit=100");
    expect(list.ok()).toBe(true);
    const body = await list.json();
    const items: { id: number; title: string }[] = body.items;
    const id = items.find((v) => v.title === TITLE)?.id;
    expect(id, `video "${TITLE}" not in /api/videos`).toBeTruthy();
    const full = await request.get(`/api/videos/${id}/stream`);
    expect(full.ok()).toBe(true);
    const size = (await full.body()).length;
    expect(size).toBeGreaterThan(100);

    await test.step("download on the watch page", async () => {
      await page.goto("/");
      await page.evaluate(() => navigator.serviceWorker.ready);
      await page.goto(`/watch/${id}`);
      await expect(
        page.getByRole("heading", { name: TITLE, level: 1 })
      ).toBeVisible();
      const actions = page.locator("[data-horde='watch-actions']");
      await expect(actions).toHaveAttribute("data-download", "none");
      await saveToDevice(page);
      await expect(actions).toHaveAttribute("data-download", "saved", {
        timeout: 45_000,
      });
    });

    await test.step("offline reload still loads the shell and plays", async () => {
      await context.setOffline(true);
      await page.reload();
      await expect(
        page.getByRole("heading", { name: TITLE, level: 1 })
      ).toBeVisible({ timeout: 20_000 });
      await expect(
        page.locator("[data-horde='connection-tag']")
      ).toHaveAttribute("data-status", "offline", { timeout: 25_000 });

      const range = await page.evaluate(async (vid) => {
        const r = await fetch(`/api/videos/${vid}/stream`, {
          headers: { Range: "bytes=0-99" },
        });
        return {
          status: r.status,
          contentRange: r.headers.get("Content-Range"),
          len: (await r.arrayBuffer()).byteLength,
        };
      }, id);
      expect(range).toEqual({
        status: 206,
        contentRange: `bytes 0-99/${size}`,
        len: 100,
      });

      const ready = await page.evaluate(async () => {
        const v = document.querySelector("video") as HTMLVideoElement | null;
        if (!v) return { error: "no video element" };
        v.muted = true;
        if (v.readyState < 2) {
          await new Promise<void>((resolve) => {
            const done = () => resolve();
            v.addEventListener("loadeddata", done, { once: true });
            v.addEventListener("canplay", done, { once: true });
            v.addEventListener("error", done, { once: true });
            setTimeout(done, 15_000);
            v.load();
          });
        }
        return { readyState: v.readyState, error: v.error?.message ?? null };
      });
      expect(ready, `console: ${logs.join(" | ")}`).toMatchObject({
        error: null,
      });
      expect(
        (ready as { readyState: number }).readyState
      ).toBeGreaterThanOrEqual(2);
    });

    await test.step("offline home lists downloads; server-only nav hidden", async () => {
      await page.goto("/");
      const offlinePage = page.locator("[data-horde='offline-page']");
      await expect(offlinePage).toBeVisible({ timeout: 20_000 });
      await expect(offlinePage.getByText(TITLE)).toBeVisible();
      await page.getByLabel("Toggle navigation menu").click();
      const nav = page.locator("[data-horde='nav-menu']");
      for (const label of ["Playlists", "History", "Download", "Import"]) {
        await expect(nav.getByText(label, { exact: true })).toHaveCount(0);
      }
      await expect(
        nav.getByRole("link", { name: "Settings", exact: true })
      ).toBeVisible();
    });

    await test.step("reconnect via connection tag", async () => {
      await context.setOffline(false);
      const tag = page.locator("[data-horde='connection-tag']");
      // It may already have auto-reconnected and vanished; click is best-effort.
      await tag.click({ timeout: 3_000 }).catch(() => {});
      await expect(tag).toHaveCount(0, { timeout: 30_000 });
    });

    await test.step("remove from /offline page", async () => {
      await page.goto("/offline");
      const offlinePage = page.locator("[data-horde='offline-page']");
      await expect(offlinePage.getByText(TITLE)).toBeVisible();
      await page
        .getByRole("button", { name: `Remove ${TITLE} from this device` })
        .click();
      await page.getByRole("button", { name: "Remove", exact: true }).click();
      await expect(offlinePage.getByText(TITLE)).toHaveCount(0);
      await expect(offlinePage.getByText("No downloads yet")).toBeVisible();
    });
  });
});

test.describe("the Offline page on a phone", () => {
  // No worker: the test answers the download's own requests.
  test.use({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    serviceWorkers: "block",
  });

  const LONG_TITLE =
    "2x R9700s + 128gb Strix Halo Unified Memory = A Very Long Title Indeed";
  const MB = 1024 * 1024;

  test("a running download and a saved video fit the screen", async ({
    page,
  }) => {
    const { items } = await (await page.request.get("/api/videos")).json();
    const [running, saved] = ["Kiln fire", "Aurora Drift"].map((title) =>
      items.find((v: { title: string }) => v.title === title)
    );
    // The download's size is answered; its first piece never comes.
    await page.route(
      new RegExp(`/api/videos/${running.id}/stream`),
      async (route) => {
        if (route.request().headers().range !== "bytes=0-0") return;
        await route.fulfill({
          status: 206,
          headers: { "Content-Range": `bytes 0-0/${600 * MB}` },
          contentType: "video/mp4",
          body: "0",
        });
      }
    );
    await page.route(new RegExp(`/api/videos/${running.id}$`), (route) =>
      route.fulfill({ json: { ...running, title: LONG_TITLE } })
    );
    const pictures: string[] = [];
    page.on("request", (req) => {
      const url = new URL(req.url());
      if (url.pathname === `/api/thumbnails/${saved.id}`)
        pictures.push(url.search);
    });

    await page.goto("/offline");
    await expect(page.getByText("No downloads yet")).toBeVisible();
    await page.evaluate(
      async ({ running, saved, title, mb }) => {
        const db = await new Promise<IDBDatabase>((resolve, reject) => {
          const open = indexedDB.open("horde-offline");
          open.onsuccess = () => resolve(open.result);
          open.onerror = () => reject(open.error);
        });
        const tx = db.transaction("items", "readwrite");
        const item = {
          contentType: "video/mp4",
          chunkSize: 4 * mb,
          extras: [],
          sponsorSegments: null,
          error: null,
        };
        tx.objectStore("items").put({
          ...item,
          videoId: running.id,
          video: { ...running, title },
          status: "queued",
          sourceUrl: `/api/videos/${running.id}/stream`,
          totalBytes: 0,
          chunksDone: 0,
          createdAt: 2,
        });
        tx.objectStore("items").put({
          ...item,
          videoId: saved.id,
          video: saved,
          status: "complete",
          sourceUrl: `/api/videos/${saved.id}/stream`,
          totalBytes: 345 * mb,
          chunksDone: 87,
          createdAt: 1,
          completedAt: 1,
        });
        await new Promise((resolve) => (tx.oncomplete = resolve));
        db.close();
      },
      { running, saved, title: LONG_TITLE, mb: MB }
    );
    pictures.length = 0;
    await page.reload();

    // How full the device is, on the heading's own line.
    const heading = page.getByRole("heading", { name: "Offline videos" });
    const used = page.locator("[data-horde='offline-storage']");
    await expect(used).toHaveText(/^\d\S* \w+ \/ \d\S* \w+ used$/);
    const [title, storage] = [
      (await heading.boundingBox())!,
      (await used.boundingBox())!,
    ];
    expect(storage.y).toBeGreaterThanOrEqual(title.y);
    expect(storage.y + storage.height).toBeLessThanOrEqual(
      title.y + title.height
    );
    expect(storage.x).toBeGreaterThan(title.x + title.width);

    const row = page.locator("li", { hasText: LONG_TITLE });
    await expect(row.getByText("Downloading · 0 B / 600 MB")).toBeVisible();
    // A long title used to push the row past the edge of the screen.
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth)
    ).toBe(390);
    const box = async (locator: import("@playwright/test").Locator) =>
      (await locator.boundingBox())!;
    const card = await box(row);
    expect(card.x + card.width).toBeLessThanOrEqual(390);

    // The buttons are beside the title, the bar under the picture, card-wide.
    const picture = await box(row.locator("div").nth(1));
    const remove = await box(row.getByRole("button", { name: /^Remove / }));
    expect(remove.y).toBeLessThan(picture.y + picture.height / 2);
    const light = row.locator("[data-horde='download-sheen']");
    await expect(light).toHaveCount(1);
    const bar = await box(light.locator(".."));
    expect(bar.y).toBeGreaterThanOrEqual(picture.y + picture.height);
    expect(bar.width).toBeGreaterThan(card.width - 30);

    // Paused: nothing runs, nothing moves.
    await row.getByRole("button", { name: /^Pause / }).tap();
    await expect(row.getByText("Paused · 0 B / 600 MB")).toBeVisible();
    await expect(light).toHaveCount(0);
    await expect(row.getByRole("button", { name: /^Resume / })).toBeVisible();

    // The saved video: its size by its two buttons, and the full picture,
    // not the list-sized one stretched over the card.
    const savedCard = page.locator("li", { hasText: "Aurora Drift" });
    const size = await box(savedCard.getByText("345 MB", { exact: true }));
    const trash = await box(
      savedCard.getByRole("button", { name: /^Remove / })
    );
    const save = await box(
      savedCard.getByRole("button", { name: /^Save .* as a video file$/ })
    );
    expect(save.x - (size.x + size.width)).toBeLessThan(16);
    expect(save.x + save.width).toBeLessThanOrEqual(trash.x + 1);
    expect(
      Math.abs(trash.y + trash.height / 2 - (size.y + size.height / 2))
    ).toBeLessThan(3);
    await savedCard.scrollIntoViewIfNeeded();
    await expect.poll(() => pictures).toEqual([""]);
  });

  test("thirty videos on their way stay one screen high", async ({ page }) => {
    const { items } = await (await page.request.get("/api/videos")).json();
    // The first one's size is answered; its first piece never comes.
    await page.route(/\/api\/videos\/\d+\/stream/, async (route) => {
      if (route.request().headers().range !== "bytes=0-0") return;
      await route.fulfill({
        status: 206,
        headers: { "Content-Range": `bytes 0-0/${600 * MB}` },
        contentType: "video/mp4",
        body: "0",
      });
    });
    await page.goto("/offline");
    await expect(page.getByText("No downloads yet")).toBeVisible();
    await expect(page.getByText(/Keep Horde open/)).toHaveCount(0);
    await page.evaluate(
      async ({ video, mb }) => {
        const db = await new Promise<IDBDatabase>((resolve, reject) => {
          const open = indexedDB.open("horde-offline");
          open.onsuccess = () => resolve(open.result);
          open.onerror = () => reject(open.error);
        });
        const tx = db.transaction("items", "readwrite");
        for (let i = 1; i <= 30; i++) {
          tx.objectStore("items").put({
            videoId: 5000 + i,
            video: { ...video, id: 5000 + i, title: `Trip video ${i}` },
            status: "queued",
            sourceUrl: `/api/videos/${5000 + i}/stream`,
            contentType: "video/mp4",
            chunkSize: 4 * mb,
            totalBytes: 0,
            chunksDone: 0,
            extras: [],
            sponsorSegments: null,
            error: null,
            createdAt: i,
          });
        }
        await new Promise((resolve) => (tx.oncomplete = resolve));
        db.close();
      },
      { video: items[0], mb: MB }
    );
    await page.reload();

    // The running one in full, the rest in turn in a box that scrolls.
    const running = page.locator("[data-horde='offline-downloading']");
    await expect(running).toHaveCount(1);
    await expect(running).toContainText("Trip video 1");
    const waiting = page.getByRole("list", { name: "Waiting to download" });
    await expect(waiting.getByRole("listitem")).toHaveCount(29);
    await expect(waiting.getByRole("listitem").first()).toContainText(
      "Trip video 2"
    );
    await expect(
      page.getByText("Keep Horde open until downloads finish.")
    ).toBeVisible();
    const bottom = await waiting.evaluate(
      (el) => el.getBoundingClientRect().bottom
    );
    expect(bottom).toBeLessThan(844);

    // Its buttons work on a row further down.
    await waiting.getByRole("button", { name: "Pause Trip video 30" }).tap();
    await expect(
      waiting.getByRole("button", { name: "Resume Trip video 30" })
    ).toBeVisible();
  });
});

test.describe("manual offline mode", () => {
  // Pings must reach the page's routes, not a service worker's cache.
  test.use({ serviceWorkers: "block" });

  test("going offline on a slow connection sticks across reloads until you reconnect", async ({
    page,
  }) => {
    const pings: string[] = [];
    page.on("request", (request) => {
      if (new URL(request.url()).pathname === "/api/ping")
        pings.push(request.url());
    });
    const slowPing = async (route: import("@playwright/test").Route) => {
      await new Promise((resolve) => setTimeout(resolve, 3_000));
      await route.continue().catch(() => {}); // the page may have moved on
    };
    await page.route(/\/api\/ping$/, slowPing);

    await page.goto("/");
    const tag = page.locator("[data-horde='connection-tag']");
    await expect(tag).toHaveAttribute("data-status", "slow", {
      timeout: 10_000,
    });
    await expect(tag).toContainText("Slow connection");
    await tag.getByRole("button", { name: "Go offline" }).click();

    const offlinePage = page.locator("[data-horde='offline-page']");
    await expect(tag).toHaveAttribute("data-status", "offline");
    await expect(offlinePage).toBeVisible();
    const offlineFlag = () =>
      page.evaluate(() => localStorage.getItem("horde:offlineMode"));
    expect(await offlineFlag()).toBe("1");

    // The connection is fine again, but the choice stands: no probing.
    await page.unroute(/\/api\/ping$/, slowPing);
    await page.clock.install();
    await page.reload();
    await expect(offlinePage).toBeVisible();
    await expect(tag).toHaveAttribute("data-status", "offline");
    const before = pings.length;
    await page.clock.fastForward("05:00");
    await page.evaluate(() => window.dispatchEvent(new Event("online")));
    await expect(tag).toHaveAttribute("data-status", "offline");
    await expect(offlinePage).toBeVisible();
    expect(pings.length, "pings after the offline reload").toBe(before);

    await tag.click();
    await expect(tag).toHaveCount(0);
    await expect(
      page.getByRole("heading", { name: "Home", level: 1 })
    ).toBeVisible();
    expect(await offlineFlag()).toBeNull();
    expect(pings.length).toBeGreaterThan(before);
  });
});
