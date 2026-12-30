import type { Page } from "@playwright/test";
import { expect, feedCard, openNav, test } from "./fixtures";

/**
 * A Download on a channel feed waits out a short countdown in a toast. Leaving
 * the page during it still starts the download; Cancel drops it for good. The
 * suite is offline: the channel's YouTube feed is answered here.
 */
const CHANNEL_URL = "https://www.youtube.com/@kiln";
const BOWL = {
  id: "chandl0bowl",
  url: "https://www.youtube.com/watch?v=chandl0bowl",
  title: "Throwing a bowl",
  duration: 600,
  in_library: false,
};

/** Stub Kiln's feed; returns the URLs of the download requests the page sent. */
async function stubKilnFeed(page: Page) {
  await page.route(/\/api\/channels(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const rows = (await response.json()) as { channel: string }[];
    await route.fulfill({
      response,
      json: rows.map((row) =>
        row.channel === "Kiln" ? { ...row, channel_url: CHANNEL_URL } : row
      ),
    });
  });
  await page.route(/\/api\/channels\/feed\?/, (route) =>
    route.fulfill({
      json: {
        channel: "Kiln",
        channel_url: CHANNEL_URL,
        entries: [BOWL],
        has_more: false,
      },
    })
  );
  await page.route(/\/api\/live\/channel\?/, (route) =>
    route.fulfill({ json: { live: null } })
  );
  // Link details and the hover warm-up would ask YouTube.
  await page.route(/\/api\/downloads\/preview\?/, (route) =>
    route.fulfill({ status: 502, json: { detail: "offline", code: "x" } })
  );
  await page.route(/\/api\/preview\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );

  /** Download requests, recorded as the browser sends them. */
  const sent: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/api\/downloads$/.test(request.url()))
      sent.push((request.postDataJSON() as { url: string }).url);
  });
  /** Download requests answered (with an existing job, so nothing is queued). */
  const posted: string[] = [];
  await page.route(/\/api\/downloads$/, async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    const jobs = (await (
      await route.fetch({ method: "GET" })
    ).json()) as object[];
    await route.fulfill({ json: jobs[0] });
    posted.push((route.request().postDataJSON() as { url: string }).url);
  });
  return { sent, posted };
}

/** Open Kiln's feed with the page's timers stopped, so no countdown runs out. */
async function openKilnWithTimeStopped(page: Page) {
  await page.clock.install();
  await page.goto("/?channel=Kiln");
  await expect(feedCard(page, BOWL.title)).toBeVisible();
  await page.clock.pauseAt(Date.now() + 1000);
}

test("a channel-feed download still starts when you leave during its countdown", async ({
  page,
}) => {
  const { posted } = await stubKilnFeed(page);
  await openKilnWithTimeStopped(page);

  await feedCard(page, BOWL.title)
    .getByRole("button", { name: `Download ${BOWL.title}`, exact: true })
    .click();
  const toast = page.locator("[data-horde='download-toast']");
  await expect(toast).toContainText("Downloading in 5s");
  expect(posted).toEqual([]);

  await openNav(page, "History");
  await expect(page).toHaveURL(/\/history/);
  // One second: enough for the page change to finish, four short of the
  // countdown, so only leaving can have started the download.
  await page.clock.runFor(1000);
  await expect(feedCard(page, BOWL.title)).toHaveCount(0);
  await expect.poll(() => posted).toEqual([BOWL.url]);
});

test("a cancelled channel-feed download is not started later or on leaving", async ({
  page,
}) => {
  const { sent } = await stubKilnFeed(page);
  await openKilnWithTimeStopped(page);

  await feedCard(page, BOWL.title)
    .getByRole("button", { name: `Download ${BOWL.title}`, exact: true })
    .click();
  const toast = page.locator("[data-horde='download-toast']");
  await expect(toast).toContainText("Downloading in");
  await toast.getByRole("button", { name: "Cancel" }).click();
  await expect(toast).toHaveCount(0);

  // Past the countdown, on the feed and after leaving it.
  await page.clock.runFor(6000);
  await openNav(page, "History");
  await expect(page).toHaveURL(/\/history/);
  await page.clock.runFor(6000);
  await expect(
    feedCard(page, BOWL.title),
    "the feed is gone, so its leave handler has run"
  ).toHaveCount(0);
  expect(sent).toEqual([]);
});

test("a downloaded Short is not listed in its channel's feed", async ({
  page,
}) => {
  await stubKilnFeed(page);
  // Kiln's one library video, first as it is and then as a Short.
  let isShort = false;
  await page.route(/\/api\/videos\?.*channel=Kiln/, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { items: object[] };
    const items = body.items.map((v) => ({ ...v, is_short: isShort }));
    await route.fulfill({ response, json: { ...body, items } });
  });
  await page.goto("/?channel=Kiln");
  await expect(feedCard(page, "Kiln fire")).toBeVisible();

  isShort = true;
  const answered = page.waitForResponse(/\/api\/videos\?.*channel=Kiln/);
  await page.reload();
  await answered;
  await expect(feedCard(page, BOWL.title)).toBeVisible();
  await expect(feedCard(page, "Kiln fire")).toHaveCount(0);
});
