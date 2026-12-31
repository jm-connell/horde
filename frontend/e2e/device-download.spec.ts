import type { Page } from "@playwright/test";
import { expect, streamQueueEvents, test } from "./fixtures";

const JOB = 900_001;
const TITLE = "Clip from another site";
const job = {
  id: JOB,
  url: "https://example.com/clip/1",
  title: TITLE,
  channel: "Some account",
  thumbnail_url: "https://i.ytimg.com/vi/e2edevice01/hqdefault.jpg",
  destination: "device",
  mine: true,
  quality_preset: "best",
  progress: 100,
  file_size: 2000,
  height_px: 360,
  device_file_path: `_device/${JOB}/clip.mp4`,
  subtitles: [{ lang: "en", auto: false }],
  created_at: "2026-01-01T00:00:00Z",
};

/** A device download that has finished, which every open page hears about. */
async function finishedDownload(page: Page) {
  const reads: string[] = [];
  const done = { ...job, status: "completed" };
  await page.route(`**/api/downloads/${JOB}`, (route) =>
    route.fulfill({ json: done })
  );
  await page.route(`**/api/downloads/${JOB}/file`, (route) => {
    reads.push("file");
    const [, from, to] = /bytes=(\d+)-(\d+)/.exec(
      route.request().headers().range ?? ""
    )!;
    const last = Math.min(Number(to), job.file_size - 1);
    return route.fulfill({
      status: 206,
      headers: { "Content-Range": `bytes ${from}-${last}/${job.file_size}` },
      contentType: "video/mp4",
      body: Buffer.alloc(last - Number(from) + 1),
    });
  });
  const picture = await (
    await page.request.get("/apple-touch-icon.png")
  ).body();
  await page.route(`**/api/downloads/${JOB}/thumbnail`, (route) =>
    route.fulfill({ contentType: "image/png", body: picture })
  );
  await page.route(`**/api/downloads/${JOB}/subtitles/en`, (route) =>
    route.fulfill({
      contentType: "text/vtt",
      body: "WEBVTT\n\n00:00.000 --> 00:59.000\nKept with the clip\n",
    })
  );
  let finished = false;
  await streamQueueEvents(page, () =>
    finished
      ? [
          {
            job_id: JOB,
            status: "completed",
            progress: 100,
            destination: "device",
            title: TITLE,
          },
        ]
      : []
  );
  return {
    reads,
    finish: () => (finished = true),
    /** The stream only repeats a finished download for some minutes. */
    forget: () => (finished = false),
  };
}

test("a device download is saved only on the device that asked for it", async ({
  page,
}) => {
  const { reads, finish, forget } = await finishedDownload(page);

  await test.step("asked for on another device: nothing is saved here", async () => {
    finish();
    const heard = page.waitForResponse(`**/api/downloads/${JOB}`);
    await page.goto("/offline");
    await heard;
    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.waitForTimeout(500);
    await expect(page.getByText("No downloads yet")).toBeVisible();
    expect(reads).toEqual([]);
  });

  await test.step("asked for here: saved on coming back, with its picture", async () => {
    forget();
    let status = "queued";
    await page.route(/\/api\/downloads$/, (route) =>
      route.fulfill({
        json:
          route.request().method() === "POST"
            ? { ...job, status }
            : // Finished, it is too old for the list: 40 came after it.
              status === "queued"
              ? [{ ...job, status }]
              : [],
      })
    );
    await page.goto("/download");
    await page
      .getByPlaceholder(
        "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
      )
      .fill(job.url);
    await page.getByRole("button", { name: /^This device/ }).click();
    await page
      .getByRole("button", { name: /^Download to this device/ })
      .click();
    await expect
      .poll(() => page.evaluate(() => localStorage.getItem("horde.deviceJobs")))
      .toContain(`"job":${JOB}`);
    await expect(
      page.getByText("To this device", { exact: true })
    ).toBeVisible();
    // Away while the server finishes it.
    await page.goto("about:blank");
    status = "completed";
    await page.goto("/offline");
    await expect.poll(() => reads.length).toBeGreaterThan(1);
    const card = page.locator("li", { hasText: TITLE });
    await expect(card).toBeVisible();
    await expect
      .poll(() =>
        card
          .locator("img")
          .evaluate((img: HTMLImageElement) => img.naturalWidth)
      )
      .toBeGreaterThan(0);
  });

  await test.step("its page shows only what there is", async () => {
    const asked: string[] = [];
    page.on("request", (req) => {
      if (req.url().includes(`/api/videos/-${JOB}/`)) asked.push(req.url());
    });
    await page.getByRole("link", { name: TITLE }).click();
    await expect(
      page.getByRole("heading", { name: TITLE, level: 1 })
    ).toBeVisible();
    // Its subtitles came along, and the player finds them where it looks.
    const captions = await page.evaluate(async (id) => {
      const kept = await caches.match(`/api/videos/-${id}/subtitles/en`);
      return (await kept?.text()) ?? null;
    }, JOB);
    expect(captions).toContain("Kept with the clip");
    await expect(
      page.getByRole("button", { name: "CC (subtitles)", includeHidden: true })
    ).toHaveCount(1);
    await page.waitForTimeout(500);
    await expect(page.locator("[data-horde='comments']")).toHaveCount(0);
    expect(asked.filter((url) => /comments|related/.test(url))).toEqual([]);
  });
});

test("on a shared browser a device download waits for the account that asked", async ({
  page,
}) => {
  const { reads } = await finishedDownload(page);
  await page.route(/\/api\/downloads$/, (route) =>
    route.fulfill({ json: [{ ...job, status: "completed" }] })
  );
  await page.goto("/offline");
  const me = (await (await page.request.get("/api/auth/state")).json()) as {
    user: { id: number };
  };
  const asked = (user: number) =>
    page.evaluate(
      ([job, user]) =>
        localStorage.setItem(
          "horde.deviceJobs",
          JSON.stringify([{ job, user }])
        ),
      [JOB, user]
    );
  await asked(me.user.id + 1);
  await page.reload();
  await expect(page.getByText("No downloads yet")).toBeVisible();
  await page.waitForTimeout(500);
  expect(reads).toEqual([]);
  await asked(me.user.id);
  await page.reload();
  await expect.poll(() => reads.length).toBeGreaterThan(1);
  await expect(page.locator("li", { hasText: TITLE })).toBeVisible();
});
