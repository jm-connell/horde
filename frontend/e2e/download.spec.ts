import { expect, queuedJobId, streamQueueEvents, test } from "./fixtures";

test("download form previews a link and switches destination", async ({
  page,
}) => {
  await page.goto("/download");
  await expect(
    page.getByText("Paste a YouTube or other supported link.")
  ).toBeVisible();
  const download = page.getByRole("button", { name: /^Download( \(|$)/ });
  await expect(download).toBeDisabled();

  await page
    .getByPlaceholder("Video or playlist URL (YouTube, etc.)")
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

  await page.getByRole("button", { name: "Save to this device" }).click();
  await expect(
    page.getByRole("button", { name: /^Download to this device/ })
  ).toBeVisible();
  await page.getByRole("button", { name: "Save to library" }).click();
  await expect(download).toBeVisible();
  await expect(page.getByRole("button", { name: "Paste" })).toBeVisible();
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
    page.getByText("Paste a YouTube or other supported link.")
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
    page.getByPlaceholder("Video or playlist URL (YouTube, etc.)")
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
    page.getByPlaceholder("Video or playlist URL (YouTube, etc.)")
  ).toHaveValue("");
});

test("a plain ?url= link prefills the form", async ({ page }) => {
  await page.goto(
    `/download?url=${encodeURIComponent("https://example.invalid/watch?v=e2eclip")}`
  );
  await expect(
    page.getByPlaceholder("Video or playlist URL (YouTube, etc.)")
  ).toHaveValue("https://example.invalid/watch?v=e2eclip");
  await expect.poll(() => new URL(page.url()).search).toBe("");
});

test("the bookmarklet help builds a link for this server", async ({ page }) => {
  await page.goto("/download");
  await page
    .getByRole("button", { name: "Send links from your browser" })
    .click();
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
