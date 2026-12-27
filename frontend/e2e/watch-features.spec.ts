import { CSRF_HEADERS, expect, test, videoCard } from "./fixtures";
import type { Locator, Page } from "@playwright/test";

/** The seeded id of the library video called `title`. */
async function videoId(page: Page, title: string): Promise<number> {
  const list = await page.request.get("/api/videos?limit=500");
  const item = (await list.json()).items.find(
    (v: { title: string }) => v.title === title
  );
  return item.id;
}

/** Make the server report `patch` on top of the real detail of video `id`. */
async function patchVideoDetail(
  page: Page,
  id: number,
  patch: Record<string, unknown>
) {
  await page.route(new RegExp(`/api/videos/${id}$`), async (route) => {
    if (route.request().method() !== "GET") return route.fallback();
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), ...patch },
    });
  });
}

/** A connected AI backend with summaries and chat switched on. */
async function enableAi(page: Page) {
  await page.route(/\/api\/ai\/status$/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), enabled: true, reachable: true },
    });
  });
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ai: { ai_summaries: true, ai_chat: true } },
  });
  expect(saved.ok()).toBe(true);
}

test("the Summary section generates a summary, with no Chat button beside it", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  await enableAi(page);
  await patchVideoDetail(page, id, {
    subtitles: [{ lang: "en", auto: false }],
  });
  const summary = "The ridge glows green all night.";
  const detail = await (await page.request.get(`/api/videos/${id}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/ai/summarize`), (route) =>
    route.fulfill({
      json: {
        ...detail,
        // The patched detail's captions, as the server would return them.
        subtitles: [{ lang: "en", auto: false }],
        ai_summary: summary,
      },
    })
  );

  await page.goto(`/watch/${id}`);
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Summary", exact: true })
  ).toBeVisible();
  await page.getByRole("button", { name: "Generate summary" }).click();
  await expect(page.getByText(summary)).toBeVisible();
  await expect(page.getByRole("button", { name: "Regenerate" })).toBeVisible();
  // Questions about the video go to Ask (in the nav), not a button here.
  await expect(
    page.getByRole("button", { name: "Chat", exact: true })
  ).toHaveCount(0);
});

test("a saved summary still shows when it cannot be generated again", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  await enableAi(page);
  // No captions: nothing to summarize from, but the summary from before stays.
  await patchVideoDetail(page, id, {
    subtitles: [],
    ai_summary: "The ridge glows green all night.",
  });
  await page.goto(`/watch/${id}`);
  const toggle = page.getByRole("button", { name: "Summary", exact: true });
  await expect(toggle).toBeVisible();
  const text = page.getByText("The ridge glows green all night.");
  if (!(await text.isVisible())) await toggle.click();
  await expect(text).toBeVisible();
  await expect(page.getByRole("button", { name: "Regenerate" })).toHaveCount(0);
});

test("with nothing picked, Ask on the watch page answers from its video", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  await enableAi(page);
  await page.route(/\/api\/ai\/help\/info$/, (route) =>
    route.fulfill({
      json: {
        model: null,
        tier: "medium",
        provider_label: "a test provider",
        local: true,
        available: true,
      },
    })
  );
  const bodies: {
    video: { library_id: number | null } | null;
    page_video: { library_id: number | null } | null;
    answer_from: string | null;
  }[] = [];
  await page.route(/\/api\/ask\/chat$/, (route) => {
    bodies.push(route.request().postDataJSON() as (typeof bodies)[number]);
    return route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: [
        { type: "thread", id: 5, title: "x" },
        { type: "scope", channels: [], video: null },
        { type: "done", message: { id: 2, role: "assistant", content: "Ok." } },
      ]
        .map((e) => `data: ${JSON.stringify(e)}\n\n`)
        .join(""),
    });
  });

  await page.goto(`/watch/${id}`);
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Ask", exact: true });
  // Nothing picked: no chip, and the question box says where questions go.
  const focus = panel.locator('[data-horde="ask-focus"]');
  await expect(focus).toHaveCount(0);
  const input = panel.getByRole("textbox", { name: "Your question" });
  await expect(input).toHaveAttribute(
    "placeholder",
    "Ask this video or Horde…"
  );
  await input.fill("What happens at the end?");
  await input.press("Enter");
  await expect(panel.getByText("Ok.")).toBeVisible();
  // Not picked: sent as the page's video.
  expect(bodies[0].video).toBeNull();
  expect(bodies[0].page_video).toEqual({ library_id: id, url: null });

  // The reply came from Horde: Ask “Aurora Drift” instead asks the video,
  // and the chat is about it from then on.
  await panel
    .getByRole("button", { name: "Ask “Aurora Drift” instead" })
    .click();
  await expect.poll(() => bodies.length).toBe(2);
  expect(bodies[1].answer_from).toBe("video");
  expect(bodies[1].video).toEqual({ library_id: id, url: null });
  await expect(focus).toHaveText("Aurora Drift");
});

/** Put the resize handle just below the fixed nav, then drag it by `dy`. */
async function dragSummaryHandle(page: Page, handle: Locator, dy: number) {
  await handle.evaluate((el) => {
    el.scrollIntoView({ block: "start" });
    window.scrollBy(0, -120);
  });
  const box = (await handle.boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x, y + dy, { steps: 10 });
  await page.mouse.up();
}

test("the AI summary cannot be dragged taller than its text", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  await enableAi(page);
  await patchVideoDetail(page, id, {
    subtitles: [{ lang: "en", auto: false }],
  });
  const summary = Array.from(
    { length: 6 },
    (_, i) =>
      `Paragraph ${i + 1}: ` + "the ridge glows green all night. ".repeat(8)
  ).join("\n\n");
  const detail = await (await page.request.get(`/api/videos/${id}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/ai/summarize`), (route) =>
    route.fulfill({
      json: {
        ...detail,
        subtitles: [{ lang: "en", auto: false }],
        ai_summary: summary,
      },
    })
  );

  await page.goto(`/watch/${id}`);
  await page.getByRole("button", { name: "Generate summary" }).click();
  const content = page.locator("[data-horde='ai-summary-content']");
  const body = page.locator("[data-horde='ai-summary-body']");
  // The box shows "Generating summary" until the response lands; measure the
  // text, not the placeholder.
  await expect(content).toContainText("Paragraph 6");
  const contentHeight = (await content.boundingBox())!.height;
  expect(contentHeight).toBeGreaterThan(160);

  // Shrink it first, so the next drag has room to grow again.
  const handle = page.getByRole("separator", { name: "Resize summary" });
  await dragSummaryHandle(page, handle, -(contentHeight - 80));
  const shrunk = (await body.boundingBox())!.height;
  expect(shrunk).toBeLessThan(contentHeight - 60);

  // Dragging far past the end of the text stops at the text.
  await dragSummaryHandle(page, handle, contentHeight);
  const grown = (await body.boundingBox())!.height;
  expect(grown).toBeGreaterThan(shrunk);
  expect(grown).toBeLessThanOrEqual(contentHeight + 2);
});

test("a related video's channel name opens the channel page", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  const other = await videoId(page, "Harbor Lights");
  const related = await (await page.request.get(`/api/videos/${other}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/related`), (route) =>
    route.fulfill({ json: [related] })
  );

  await page.goto(`/watch/${id}`);
  const channelLink = page
    .locator("aside")
    .getByRole("link", { name: related.channel });
  await expect(channelLink).toBeVisible();
  await expect(channelLink).toHaveAttribute(
    "href",
    `/?channel=${encodeURIComponent(related.channel)}`
  );

  await channelLink.click();
  await expect(page).toHaveURL(
    new RegExp(`/\\?channel=${encodeURIComponent(related.channel)}$`)
  );
  await expect(
    page.getByRole("heading", { name: related.channel, level: 1 })
  ).toBeVisible();
});

test("related videos list under the player and open their watch page", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  const other = await videoId(page, "Harbor Lights");
  const related = await (await page.request.get(`/api/videos/${other}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/related`), (route) =>
    route.fulfill({ json: [related] })
  );
  await page.goto(`/watch/${id}`);
  await expect(
    page.getByRole("heading", { name: "More like this" })
  ).toBeVisible();
  await page
    .getByRole("link", { name: /Harbor Lights/ })
    .first()
    .click();
  await expect(page).toHaveURL(new RegExp(`/watch/${other}$`));
  await expect(
    page.getByRole("heading", { name: "Harbor Lights", level: 1 })
  ).toBeVisible();
});

test("after the downloads, related videos go on with ones that are not", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  const other = await videoId(page, "Harbor Lights");
  const source = "https://www.youtube.com/watch?v=aurora00001";
  await patchVideoDetail(page, id, { source_url: source });
  const related = await (await page.request.get(`/api/videos/${other}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/related`), (route) =>
    route.fulfill({
      json: [
        { ...related, view_count: 4100, published_at: "2020-01-02T00:00:00Z" },
      ],
    })
  );
  const entry = (n: number, extra = {}) => ({
    id: `fresh${n}`,
    url: `https://www.youtube.com/watch?v=fresh${n}`,
    title: `Fresh video ${n}`,
    duration: 75,
    thumbnail_url: null,
    channel: "Other Channel",
    in_library: false,
    video_id: null,
    ...extra,
  });
  await page.route(/\/api\/preview\/related\?/, (route) => {
    expect(new URL(route.request().url()).searchParams.get("url")).toBe(source);
    return route.fulfill({
      json: {
        // The download listed already is not listed twice.
        items: [
          entry(1, {
            title: "Harbor Lights",
            in_library: true,
            video_id: other,
          }),
          entry(2),
        ],
        next_cursor: null,
      },
    });
  });
  await page.goto(`/watch/${id}`);
  await expect(
    page.getByRole("heading", { name: "More like this" })
  ).toBeVisible();
  const downloaded = page.getByRole("link", { name: /Harbor Lights/ });
  await downloaded.last().scrollIntoViewIfNeeded();
  await expect(page.getByText("4.1K views").first()).toBeVisible();
  await expect(page.getByText(/^\d+y ago$/).first()).toBeVisible();
  const fresh = page.getByRole("link", { name: /Fresh video 2/ });
  await expect(fresh).toBeVisible();
  await expect(downloaded).toHaveCount(1);
  await expect(fresh).toHaveAttribute("href", /\/watch\?url=.*fresh2/);
});

test("a related row opens its video from anywhere on the row", async ({
  page,
}) => {
  const id = await videoId(page, "Aurora Drift");
  const other = await videoId(page, "Harbor Lights");
  const related = await (await page.request.get(`/api/videos/${other}`)).json();
  await page.route(new RegExp(`/api/videos/${id}/related`), (route) =>
    route.fulfill({ json: [related] })
  );
  await page.goto(`/watch/${id}`);
  const row = page.locator("aside [data-horde='related-item']").first();
  await expect(row).toBeVisible();
  // The thumbnail is not a separate link: one tab stop per video.
  await expect(row.getByRole("link", { name: /Harbor Lights/ })).toHaveCount(1);
  // The bottom-right corner is below the text, not on a link of its own.
  const box = (await row.boundingBox())!;
  await page.mouse.click(box.x + box.width - 4, box.y + box.height - 4);
  await expect(page).toHaveURL(new RegExp(`/watch/${other}$`));
});

test("deleting a video from the watch page removes it from the library", async ({
  page,
}) => {
  const id = await videoId(page, "Kiln fire");
  await page.goto(`/watch/${id}`);
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await page
    .getByRole("button", { name: "Move to trash", exact: true })
    .click();
  await expect(page).toHaveURL(/\/$/);
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(videoCard(page, "Kiln fire")).toHaveCount(0);
  expect((await page.request.get(`/api/videos/${id}`)).status()).toBe(404);
});

test("replacing the file with another quality asks first, then sends it", async ({
  page,
}) => {
  const id = await videoId(page, "Kiln fire");
  await patchVideoDetail(page, id, {
    source_url: "https://example.test/watch?v=kiln",
  });
  const detail = await (await page.request.get(`/api/videos/${id}`)).json();
  let body: { quality_preset?: string } | null = null;
  await page.route(new RegExp(`/api/videos/${id}/redownload$`), (route) => {
    body = route.request().postDataJSON();
    return route.fulfill({ json: detail });
  });
  await page.goto(`/watch/${id}`);
  await page.getByRole("button", { name: "Download", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Download" });
  await panel.getByRole("button", { name: /^Library/ }).click();
  await expect(
    panel.getByRole("button", { name: "Already in your library" })
  ).toBeDisabled();
  await panel.getByRole("button", { name: /^720p/ }).click();
  const replace = panel.getByRole("button", { name: /^Replace with 720p/ });
  await replace.click();

  // Turned down, nothing is sent and the panel is still there.
  const ask = page.getByRole("dialog", { name: "Replace it with 720p?" });
  await ask.getByRole("button", { name: "Cancel" }).click();
  expect(body).toBeNull();
  await replace.click();
  await ask.getByRole("button", { name: "Replace" }).click();
  await expect(page.getByText(/switches over when it is ready/)).toBeVisible();
  await expect(panel).toHaveCount(0);
  expect(body).toMatchObject({ quality_preset: "720p" });
});

test("the mini player stays hidden while the next video loads and on a missing video", async ({
  page,
}) => {
  const a = await videoId(page, "Aurora Drift");
  const b = await videoId(page, "Harbor Lights");
  const related = await (await page.request.get(`/api/videos/${b}`)).json();
  await page.route(new RegExp(`/api/videos/${a}/related`), (route) =>
    route.fulfill({ json: [related] })
  );
  await page.goto(`/watch/${a}`);
  await expect(
    page.getByRole("heading", { name: "Aurora Drift", level: 1 })
  ).toBeVisible();

  const mini = page.getByLabel("Drag to resize mini player");
  await page.route(new RegExp(`/api/videos/${b}$`), async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2500));
    await route.fallback();
  });
  await page
    .getByRole("link", { name: /Harbor Lights/ })
    .first()
    .click();
  await expect(page.getByText("Loading…")).toBeVisible();
  await expect(mini).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Harbor Lights", level: 1 })
  ).toBeVisible();

  // A video that does not exist shows the error page, still without the mini player.
  await page.evaluate(() => {
    window.history.pushState({}, "", "/watch/987654");
    window.dispatchEvent(new PopStateEvent("popstate"));
  });
  await expect(page.getByText("Video not found")).toBeVisible();
  await expect(mini).toHaveCount(0);
});
