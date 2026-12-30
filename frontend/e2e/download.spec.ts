import type { APIRequestContext, Page } from "@playwright/test";
import {
  contextAs,
  CSRF_HEADERS,
  expect,
  queuedJobId,
  streamQueueEvents,
  test,
} from "./fixtures";

test("download form previews a link and switches destination", async ({
  page,
}) => {
  await page.goto("/download");
  await expect(
    page.getByRole("heading", { name: "Download", level: 1 })
  ).toBeVisible();
  const download = page.getByRole("button", { name: /^Download( \(|$)/ });
  await expect(download).toBeDisabled();

  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill("https://example.invalid/watch?v=e2eclip");
  await expect(page.getByPlaceholder("Auto-detected").first()).toHaveValue(
    "E2E preview clip",
    { timeout: 15_000 }
  );
  await expect(page.getByRole("button", { name: "Quality" })).toContainText(
    "720p"
  );
  await expect(download).toBeEnabled();

  await page.getByRole("button", { name: "Quality" }).click();
  await page.getByRole("option", { name: /1080p/ }).click();
  await expect(page.getByRole("button", { name: "Quality" })).toContainText(
    "1080p"
  );

  await page.getByRole("button", { name: /^This device/ }).click();
  await expect(
    page.getByRole("button", { name: /^Download to this device/ })
  ).toBeVisible();
  await page.getByRole("button", { name: /^Library On/ }).click();
  await expect(download).toBeVisible();
  await expect(page.getByRole("button", { name: "Paste" })).toBeVisible();
});

test("a list of links with a YouTube Short in it sends them all", async ({
  page,
}) => {
  const links = [
    "https://www.youtube.com/shorts/e2eshort001",
    "https://www.youtube.com/watch?v=e2elong0001",
  ];
  let sent: string[] = [];
  await page.route(/\/api\/downloads\/bulk$/, async (route) => {
    sent = (route.request().postDataJSON() as { urls: string[] }).urls;
    await route.fulfill({ json: { jobs: [], skipped: 0, skips: [] } });
  });
  await page.goto("/download");
  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill(links.join(", "));
  await page.locator("form button[type=submit]").click();
  await expect.poll(() => sent).toEqual(links);
});

test("no Paste button where the Clipboard API is unavailable", async ({
  page,
}) => {
  // A plain http:// origin (LAN name, Tailscale, Docker port) has no
  // navigator.clipboard, so the button could not read anything.
  await page.addInitScript(() => {
    Object.defineProperty(Navigator.prototype, "clipboard", {
      configurable: true,
      get: () => undefined,
    });
  });
  await page.goto("/download");
  await expect(
    page.getByRole("heading", { name: "Download", level: 1 })
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Paste" })).toHaveCount(0);
});

test("queue shows active, failed, and finished jobs and can pause", async ({
  page,
}) => {
  await page.goto("/download");
  await expect(page.getByText("Queued night drive")).toBeVisible();
  await expect(page.getByText("Queued", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Pause all" }).click();
  await expect(page.getByRole("button", { name: "Resume all" })).toBeVisible();
  await expect(page.getByText("Paused", { exact: true })).toBeVisible();

  await expect(
    page.getByRole("heading", { name: "Recent downloads" })
  ).toBeVisible();
  await expect(page.getByText("Failed extract")).toBeVisible();
  await expect(page.getByText("Bot check", { exact: true })).toBeVisible();
  await expect(page.getByText("Finished kiln tour")).toBeVisible();
  await expect(page.getByRole("button", { name: "Clear all" })).toBeVisible();
});

test("a light moves along the bar while a download runs", async ({ page }) => {
  const id = await queuedJobId(page);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/download");
  const sheen = page.locator("[data-horde='download-sheen']");
  await expect(page.getByText("Queued night drive")).toBeVisible();
  // Queued (or paused): nothing runs, nothing moves.
  await expect(sheen).toHaveCount(0);

  frames = [
    {
      job_id: id,
      status: "downloading",
      progress: 40,
      downloaded_bytes: 400,
      total_bytes: 1000,
    },
  ];
  await expect(page.getByText("40%", { exact: true })).toBeVisible();
  await expect(sheen).toHaveCount(1);

  // Merging reports no percentage: the light runs along the empty track.
  frames = [
    { job_id: id, status: "processing", stage: "merging", progress: 0 },
  ];
  await expect(page.getByText("Merging…", { exact: true })).toBeVisible();
  await expect(sheen).toHaveCount(1);
});

test("the Download link rings the progress of running downloads", async ({
  page,
}) => {
  const id = await queuedJobId(page);
  let frames: object[] = [];
  await streamQueueEvents(page, () => frames);
  await page.goto("/history");
  const link = page
    .locator("header[data-horde='nav']")
    .getByRole("link", { name: /^Download/ });
  const ring = link.locator("[data-current-value]");
  // Only queued: the count, but nothing is running yet.
  await expect(link).toContainText("1");
  await expect(ring).toHaveCount(0);
  const barHeight = () =>
    page
      .locator("header[data-horde='nav']")
      .evaluate((bar) => bar.getBoundingClientRect().height);
  const height = await barHeight();

  frames = [
    {
      job_id: id,
      status: "downloading",
      progress: 40,
      downloaded_bytes: 400,
      total_bytes: 1000,
    },
  ];
  await expect(ring).toHaveAttribute("data-current-value", "40");
  // The ring is taller than the count: the bar, and the page under it, stay.
  expect(await barHeight()).toBe(height);

  // The ring goes with the count when the count is turned off.
  await page.goto("/settings?tab=library");
  await page
    .getByRole("switch", { name: /Show active download count/ })
    .click();
  await expect(ring).toHaveCount(0);
  await expect(link).not.toContainText("1");
});

test("a download waiting for disk space says why, with a link to the limit", async ({
  page,
}) => {
  const reason = "Paused: library is at its 55 GB limit";
  // The e2e server never dispatches jobs, so hold the seeded queued job by hand.
  await page.route("**/api/downloads", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const response = await route.fetch();
    const jobs = (await response.json()) as {
      status: string;
      held_reason?: string | null;
    }[];
    for (const job of jobs) {
      if (job.status === "queued") job.held_reason = reason;
    }
    await route.fulfill({ response, json: jobs });
  });

  await page.goto("/download");
  await expect(page.getByText("Queued night drive")).toBeVisible();
  await expect(page.getByText("Waiting", { exact: true })).toBeVisible();
  await expect(page.getByText(reason)).toHaveCount(2); // the banner and the card
  await expect(
    page.getByRole("status").filter({ hasText: reason })
  ).toContainText("start by themselves");
  await page.getByRole("link", { name: "Storage settings" }).click();
  await expect(page).toHaveURL(/\/settings\?tab=system/);
});

test("a shared link fills the form and previews, but never queues itself", async ({
  page,
}) => {
  const queued: string[] = [];
  page.on("request", (req) => {
    if (req.method() === "POST" && req.url().includes("/api/downloads")) {
      queued.push(req.url());
    }
  });
  // What Android's share sheet sends for a YouTube share: the link is in text.
  const shared = new URLSearchParams({
    title: "E2E preview clip",
    text: "Check this out https://example.invalid/watch?v=e2eclip",
  });
  await page.goto(`/download?${shared}`);

  await expect(
    page.getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
  ).toHaveValue("https://example.invalid/watch?v=e2eclip");
  await expect(page.getByPlaceholder("Auto-detected").first()).toHaveValue(
    "E2E preview clip",
    { timeout: 15_000 }
  );
  // The parameters are gone, so a reload does not redo the lookup.
  await expect.poll(() => new URL(page.url()).search).toBe("");
  expect(new URL(page.url()).pathname).toBe("/download");
  // Nothing was queued until the user clicks Download.
  expect(queued).toEqual([]);
  const download = page.getByRole("button", { name: /^Download( \(|$)/ });
  await expect(download).toBeEnabled();

  await page.reload();
  await expect(
    page.getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
  ).toHaveValue("");
});

test("a plain ?url= link prefills the form", async ({ page }) => {
  await page.goto(
    `/download?url=${encodeURIComponent("https://example.invalid/watch?v=e2eclip")}`
  );
  await expect(
    page.getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
  ).toHaveValue("https://example.invalid/watch?v=e2eclip");
  await expect.poll(() => new URL(page.url()).search).toBe("");
});

test("the bookmarklet help builds a link for this server", async ({ page }) => {
  await page.goto("/download");
  await page.getByRole("button", { name: "Send links via bookmark" }).click();
  const link = page.getByRole("link", { name: "Send to Horde" });
  const href = await link.getAttribute("href");
  expect(href).toMatch(/^javascript:/);
  expect(href).toContain(`${new URL(page.url()).origin}/download?url=`);
});

test("a download from a new channel offers to subscribe", async ({ page }) => {
  // The server asks about new channels (new_channel_subscribe = ask): its
  // answer for the finished job carries the prompt until it is answered.
  let answered = false;
  await page.route(/\/api\/downloads$/, async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    const jobs = (await response.json()) as { title: string | null }[];
    return route.fulfill({
      response,
      json: jobs.map((job) =>
        job.title === "Finished kiln tour" && !answered
          ? {
              ...job,
              subscribe_prompt: {
                channel_url: "https://youtube.com/@kilnprompt",
                channel_name: "Kiln Prompt",
              },
            }
          : job
      ),
    });
  });
  const subscribed = page.waitForRequest(
    (r) => r.url().endsWith("/api/follows") && r.method() === "PUT"
  );
  await page.goto("/download");
  const tag = page.getByRole("group", { name: "New channel: Kiln Prompt" });
  await expect(tag).toBeVisible();
  answered = true;
  await tag.getByRole("button", { name: "Subscribe" }).click();
  expect((await subscribed).postDataJSON()).toMatchObject({
    channel_url: "https://youtube.com/@kilnprompt",
  });
  await expect(page.getByText("Subscribed to Kiln Prompt")).toBeVisible();
  await expect(tag).toBeHidden();
});

type Job = {
  id: number;
  url: string;
  status: string;
  title: string | null;
  title_override: string | null;
};

test("a queued download can be renamed, cancelled and cleared; a failed one retried", async ({
  page,
  request,
}) => {
  const jobs = async () =>
    (await (await request.get("/api/downloads")).json()) as Job[];
  const card = (title: string) =>
    page.locator(".ui-panel").filter({ hasText: title }).last();

  await page.goto("/download");
  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill("https://example.invalid/watch?v=e2eclip");
  await expect(page.getByPlaceholder("Auto-detected").first()).toHaveValue(
    "E2E preview clip"
  );
  await page.getByRole("button", { name: /^Download( \(|$)/ }).click();

  // The new job is on the server and on the page, waiting its turn. The e2e
  // server never runs yt-dlp, so its title stays unknown ("Working…").
  await expect
    .poll(async () => (await jobs()).filter((j) => j.url.includes("e2eclip")))
    .toHaveLength(1);
  const fresh = card("Working…");
  await expect(fresh.getByText("Queued", { exact: true })).toBeVisible();

  // Renaming a waiting job is saved on the job, not just on the card.
  await fresh.getByRole("button", { name: "Edit title" }).click();
  await page.getByPlaceholder("Title").fill("My renamed clip");
  await page.getByPlaceholder("Title").press("Enter");
  await expect
    .poll(
      async () =>
        (await jobs()).find((j) => j.url.includes("e2eclip"))?.title_override
    )
    .toBe("My renamed clip");
  await page.reload();
  const renamed = card("My renamed clip");
  await expect(renamed).toBeVisible();

  // Cancelling asks first, then stops the job.
  await renamed.getByRole("button", { name: "Cancel download" }).click();
  // The other answer is not a second "Cancel".
  await expect(
    page.getByRole("dialog").getByRole("button", { name: "Keep downloading" })
  ).toBeVisible();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Cancel download" })
    .click();
  await expect
    .poll(
      async () => (await jobs()).find((j) => j.url.includes("e2eclip"))?.status
    )
    .toBe("cancelled");
  // It can be asked for again, and taking its card away loses no video.
  await expect(renamed.getByRole("button", { name: "Retry" })).toBeVisible();
  await renamed.getByRole("button", { name: "Remove from list" }).click();
  const remove = page.getByRole("dialog", { name: "Remove this card?" });
  await expect(remove).toContainText("Nothing was saved");
  await remove.getByRole("button", { name: "Cancel" }).click();

  // The seeded bot-check failure is put back in the queue and moves up to
  // the active downloads.
  const failed = card("Failed extract");
  await failed.getByRole("button", { name: "Retry" }).click();
  await expect
    .poll(
      async () =>
        (await jobs()).find((j) => j.title === "Failed extract")?.status
    )
    .toBe("queued");
  await expect(
    page.getByRole("button", { name: "Active downloads 2" })
  ).toBeVisible();
  await expect(failed.getByRole("button", { name: "Retry" })).toHaveCount(0);

  // Clear all drops what is finished or cancelled and keeps what still runs.
  await page.getByRole("button", { name: "Clear all" }).click();
  await expect(page.getByText("Finished kiln tour")).toBeHidden();
  await expect(page.getByText("My renamed clip")).toBeHidden();
  await expect(page.getByText("Queued night drive")).toBeVisible();
  await expect(page.getByText("Failed extract")).toBeVisible();
  expect((await jobs()).map((j) => j.status).sort()).toEqual([
    "queued",
    "queued",
  ]);
});

test("saving a library video to the device downloads its file", async ({
  page,
}) => {
  const { items } = await (await page.request.get("/api/videos")).json();
  const kiln = items.find((v: { title: string }) => v.title === "Kiln fire");
  await page.goto(`/watch/${kiln.id}`);
  await expect(
    page.getByRole("heading", { name: "Kiln fire", level: 1 })
  ).toBeVisible();

  await page.getByRole("button", { name: "More actions" }).click();
  const saving = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: "Save as a video file" }).click();
  const download = await saving;
  expect(new URL(download.url()).pathname).toBe(`/api/videos/${kiln.id}/file`);
  expect(download.suggestedFilename()).toMatch(/\.mp4$/);

  const file = await page.request.get(download.url());
  expect(file.status()).toBe(200);
  expect(file.headers()["content-disposition"]).toMatch(/^attachment/);
  expect((await file.body()).length).toBeGreaterThan(100);
});

test("a link that cannot be read does not keep the last video's title", async ({
  page,
}) => {
  await page.route(/\/api\/downloads\/preview\?.*unreadable/, (route) =>
    route.fulfill({
      status: 400,
      json: { detail: "Could not read link", code: "extract_failed" },
    })
  );
  await page.goto("/download");
  const url = page.getByLabel("Video URL");
  const title = page.getByPlaceholder("Auto-detected").first();
  await url.fill("https://example.invalid/watch?v=e2eclip");
  await expect(title).toHaveValue("E2E preview clip", { timeout: 15_000 });
  await url.fill("https://example.invalid/unreadable");
  await expect(page.getByText("Could not read link")).toBeVisible();
  await expect(title).toHaveValue("");
});

test("two links pasted on two lines are both kept", async ({ page }) => {
  await page.goto("/download");
  const url = page.getByLabel("Video URL");
  await url.focus();
  await url.evaluate((el) => {
    const data = new DataTransfer();
    data.setData(
      "text/plain",
      "https://youtu.be/aaaaaaaaaaa\nhttps://youtu.be/bbbbbbbbbbb"
    );
    el.dispatchEvent(
      new ClipboardEvent("paste", {
        clipboardData: data,
        bubbles: true,
        cancelable: true,
      })
    );
  });
  await expect(url).toHaveValue(
    "https://youtu.be/aaaaaaaaaaa, https://youtu.be/bbbbbbbbbbb"
  );
});

test("a download that ended before its title was known shows its link", async ({
  page,
}) => {
  await page.route(/\/api\/downloads$/, async (route) => {
    const response = await route.fetch();
    const [seed] = (await response.json()) as Record<string, unknown>[];
    const untitled = { ...seed, title: null, title_override: null };
    await route.fulfill({
      response,
      json: [
        {
          ...untitled,
          id: 9101,
          status: "error",
          url: "https://www.youtube.com/watch?v=e2efailed01",
        },
        {
          ...untitled,
          id: 9102,
          status: "cancelled",
          url: "https://vimeo.com/76979871",
        },
        { ...untitled, id: 9103, status: "cancelled", url: "" },
        {
          ...untitled,
          id: 9104,
          status: "queued",
          url: "https://example.invalid/waiting",
        },
      ],
    });
  });
  await page.goto("/download");
  await expect(
    page.getByText("youtube.com/watch?v=e2efailed01", { exact: true })
  ).toBeVisible();
  await expect(
    page.getByText("vimeo.com/76979871", { exact: true })
  ).toBeVisible();
  await expect(page.getByText("Untitled video", { exact: true })).toBeVisible();
  // Only what still waits or runs is being worked on.
  await expect(page.getByText("Working…")).toHaveCount(1);
});

test("other people's downloads are named as theirs, and cleared only on request", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  const member = await contextAs(browser, baseURL, "member");
  /** A download to a device that was cancelled, so it is in the recent ones. */
  const deviceJob = async (api: APIRequestContext, name: string) => {
    const added = await api.post("/api/downloads", {
      headers: CSRF_HEADERS,
      data: {
        url: `https://example.invalid/watch?v=${name}`,
        quality_preset: "720p",
        destination: "device",
        title_override: name,
      },
    });
    expect(added.ok(), await added.text()).toBeTruthy();
    const { id } = (await added.json()) as Job;
    const ended = await api.post(`/api/downloads/${id}/cancel`, {
      headers: CSRF_HEADERS,
    });
    expect(ended.ok()).toBeTruthy();
  };
  await deviceJob(member.request, "Members clip");
  await deviceJob(request, "Admins clip");

  // The administrator is told whose device; nobody else is.
  const card = (on: Page, title: string) =>
    on.locator(".ui-panel").filter({ hasText: title }).last();
  await page.goto("/download");
  await expect(card(page, "Members clip")).toContainText("To member’s device");
  await expect(card(page, "Admins clip")).toContainText("To your device");
  const theirs = await member.newPage();
  await theirs.goto("/download");
  await expect(card(theirs, "Members clip")).toContainText("To your device");
  await expect(card(theirs, "Admins clip")).toContainText("To another device");

  // The list is everyone's: a member takes only their own cards off it.
  const remove = { name: "Remove from list" };
  await expect(
    card(theirs, "Members clip").getByRole("button", remove)
  ).toBeVisible();
  await expect(
    card(theirs, "Admins clip").getByRole("button", remove)
  ).toHaveCount(0);
  await expect(
    card(page, "Members clip").getByRole("button", remove)
  ).toBeVisible();

  // A member clears their own list only.
  await theirs.getByRole("button", { name: "Clear yours" }).click();
  await expect(theirs.getByText("Members clip")).toHaveCount(0);
  await expect(theirs.getByText("Admins clip")).toBeVisible();
  await theirs.getByRole("button", { name: "Clear yours" }).click();
  await expect(
    theirs.getByText("None of these downloads are yours")
  ).toBeVisible();

  // An administrator too, unless they say it is for everybody.
  await deviceJob(member.request, "Members second clip");
  await page.reload();
  await page.getByRole("button", { name: "Clear all" }).click();
  const ask = page.getByRole("dialog", {
    name: "Clear other people’s downloads too?",
  });
  await expect(ask).toContainText("1 finished download of other people");
  await ask.getByRole("button", { name: "Keep them" }).click();
  await expect(page.getByText("Admins clip")).toHaveCount(0);
  await expect(page.getByText("Members second clip")).toBeVisible();
  await page.getByRole("button", { name: "Clear all" }).click();
  await ask.getByRole("button", { name: "Clear for everybody" }).click();
  await expect(page.getByText("Members second clip")).toHaveCount(0);
  await member.close();
});
