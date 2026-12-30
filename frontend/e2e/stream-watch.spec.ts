import {
  CSRF_HEADERS,
  contextAs,
  expect,
  openSearchBox,
  test,
} from "./fixtures";
import type { Page, Request } from "@playwright/test";

const STREAM_URL = "https://video.example.test/watch?v=abc123";
const WATCH = `/watch?url=${encodeURIComponent(STREAM_URL)}&channel=Test%20Channel`;
const SUMMARY = "A walk along the ridge at dusk.";
/** Three days and two hours ago ("3d ago"), clear of the next day's boundary. */
const POSTED = new Date(Date.now() - (3 * 24 + 2) * 3600 * 1000).toISOString();

const META = {
  id: "abc123",
  title: "Ridge at dusk",
  channel: "Test Channel",
  channel_url: null,
  description: "A quiet evening hike with no timestamps in the description.",
  duration: 600,
  thumbnail_url: null,
  source_url: STREAM_URL,
  library_video_id: null,
  subtitles: [{ lang: "en", auto: false }],
  available_presets: [],
  view_count: 1200,
  published_at: POSTED,
};

type StreamAiState = {
  youtube_id: string;
  supported: boolean;
  summary: string | null;
  summary_model: string | null;
  summary_cost: number | null;
  chapters: { start_sec: number; title: string }[];
  has_captions: boolean | null;
  expires_at: string | null;
};

/** The request is a CSRF-protected JSON POST with exactly this body. */
function expectMutation(request: Request, body: Record<string, unknown>) {
  expect(request.headers()["x-horde-request"]).toBeTruthy();
  expect(request.postDataJSON()).toEqual(body);
}

/** A connected AI backend with summaries, chat and chapters switched on. */
async function enableAi(page: Page, admin: Page = page) {
  await page.route(/\/api\/ai\/status$/, async (route) => {
    let response;
    let status: Record<string, unknown>;
    try {
      response = await route.fetch();
      status = await response.json();
    } catch {
      // The page closed (test over) while a status poll was in flight.
      return;
    }
    await route.fulfill({
      response,
      json: { ...status, enabled: true, reachable: true },
    });
  });
  const saved = await admin.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ai: { ai_summaries: true, ai_chat: true, ai_chapters: true } },
  });
  expect(saved.ok()).toBe(true);
}

/** Mock the stream endpoints; returns the mutable server-side AI state. */
async function mockStream(page: Page, related: unknown[] = []) {
  const state: StreamAiState = {
    youtube_id: "abc123",
    supported: true,
    summary: null,
    summary_model: null,
    summary_cost: null,
    chapters: [],
    has_captions: null,
    expires_at: null,
  };
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({ json: META })
  );
  // No yt-dlp in e2e: playback just fails to load.
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(/\/api\/preview\/ai\?/, (route) =>
    route.fulfill({ json: state })
  );
  await page.route(/\/api\/preview\/ai\/summarize$/, (route) => {
    expectMutation(route.request(), { url: STREAM_URL, force: false });
    state.summary = SUMMARY;
    state.has_captions = true;
    state.expires_at = "2026-11-16T12:00:00Z";
    return route.fulfill({ json: state });
  });
  await page.route(/\/api\/preview\/ai\/chapters$/, (route) => {
    expectMutation(route.request(), { url: STREAM_URL, force: false });
    state.chapters = [
      { start_sec: 0, title: "Trailhead" },
      { start_sec: 120, title: "Summit push" },
    ];
    state.has_captions = true;
    return route.fulfill({ json: state });
  });
  // Questions go to Ask, with the stream as the video; Ask answers with AI.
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
  await page.route(/\/api\/ask\/chat$/, (route) => {
    expect(route.request().headers()["x-horde-request"]).toBe("1");
    const body = route.request().postDataJSON() as {
      message: string;
      page_video: { library_id: number | null; url: string | null } | null;
    };
    expect(body.message).toBe("What is it about?");
    expect(body.page_video).toEqual({ library_id: null, url: STREAM_URL });
    const events = [
      { type: "thread", id: 6, title: "What is it about?" },
      {
        type: "scope",
        channels: [],
        video: {
          library_id: null,
          youtube_id: null,
          url: STREAM_URL,
          title: "Ridge at dusk",
        },
      },
      { type: "token", text: "Mostly " },
      { type: "token", text: "about a hike." },
      {
        type: "done",
        message: {
          id: 2,
          role: "assistant",
          content: "Mostly about a hike.",
        },
      },
    ];
    return route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""),
    });
  });
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({ json: { items: related, next_cursor: null } })
  );
  return state;
}

test("a streamed video gets an AI summary with a retention note, and Ask answers from it", async ({
  page,
}) => {
  await enableAi(page);
  await mockStream(page);
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();

  // Nothing summarizes a stream on its own: the section starts collapsed, and
  // opening it writes the summary.
  const toggle = page.getByRole("button", { name: "Summary", exact: true });
  await expect(toggle).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Generate summary" })
  ).not.toBeInViewport();
  await toggle.click();
  await expect(page.getByText(SUMMARY)).toBeVisible();
  await expect(page.getByText(/Saved until Nov 16, 2026/)).toBeVisible();
  await expect(page.getByText(/downloading the video keeps it/)).toBeVisible();

  // Nothing picked in Ask: its questions go to the stream on this page.
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  const panel = page.getByRole("dialog", { name: "Ask", exact: true });
  const input = panel.getByRole("textbox", { name: "Your question" });
  await expect(input).toHaveAttribute(
    "placeholder",
    "Ask this video or Horde…"
  );
  await input.fill("What is it about?");
  await input.press("Enter");
  await expect(panel.getByText("Mostly about a hike.")).toBeVisible();
});

test("a stream's summary waits while its captions load instead of failing", async ({
  page,
}) => {
  await enableAi(page);
  const state = await mockStream(page);
  let calls = 0;
  await page.route(/\/api\/preview\/ai\/summarize$/, (route) => {
    calls += 1;
    if (calls === 1) {
      return route.fulfill({
        status: 502,
        json: {
          detail: "Could not load this video's captions; try again",
          code: "captions_unavailable",
        },
      });
    }
    state.summary = SUMMARY;
    state.has_captions = true;
    return route.fulfill({ json: state });
  });
  await page.goto(WATCH);
  await page.getByRole("button", { name: "Summary", exact: true }).click();
  // Still waiting after the first answer: no error is shown.
  await expect.poll(() => calls).toBe(1);
  await expect(page.getByText("Generating summary")).toBeVisible();
  await expect(page.getByText(/Could not load/)).toHaveCount(0);
  await expect(page.getByText(SUMMARY)).toBeVisible();
  expect(calls).toBe(2);
  await expect(page.getByText(/Could not load/)).toHaveCount(0);
});

test("AI chapters generated for a stream replace the empty chapter list", async ({
  page,
}) => {
  await enableAi(page);
  await mockStream(page);
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();

  await expect(page.getByRole("button", { name: /Trailhead/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Generate chapters" }).click();
  await expect(page.getByRole("button", { name: /Trailhead/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Summit push/ })).toBeVisible();
  // The player's control bar shows the current chapter too.
  await expect(page.getByText("· Trailhead")).toBeVisible();
  const note = page.getByText(/AI generated chapters/);
  await expect(note).toBeVisible();
  // The note labels the chapters: right over their list whether the list
  // sits beside the description (wide) or under it (phone).
  const noteBox = await note.boundingBox();
  const listBox = await page
    .getByRole("button", { name: /Trailhead/ })
    .boundingBox();
  expect(noteBox && listBox).toBeTruthy();
  const gap = listBox!.y - (noteBox!.y + noteBox!.height);
  expect(gap).toBeGreaterThan(0);
  expect(gap).toBeLessThan(40);
});

test("on a phone the control bar stays on one line, and so do a stream's details", async ({
  page,
}) => {
  await page.setViewportSize({ width: 430, height: 932 });
  const state = await mockStream(page);
  state.chapters = [{ start_sec: 0, title: "Upgrading from the old machine" }];
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();

  const centerY = async (loc: ReturnType<Page["locator"]>) => {
    const box = await loc.boundingBox();
    expect(box).not.toBeNull();
    return box!.y + box!.height / 2;
  };
  // Play and the right-hand buttons share one row.
  const play = page.getByRole("button", { name: /^(Play|Pause)$/ });
  const speed = page.getByTitle("Playback speed");
  await expect(play).toBeVisible();
  expect(Math.abs((await centerY(play)) - (await centerY(speed)))).toBeLessThan(
    6
  );
  // The details share one line, as a library video's do.
  const channel = page.getByRole("link", { name: "Test Channel" });
  expect(await channel.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(
    true
  );
  const channelBox = (await channel.boundingBox())!;
  const posted = page.getByText("3d ago", { exact: true });
  expect(
    Math.abs((await centerY(posted)) - (await centerY(channel)))
  ).toBeLessThan(6);
  expect((await posted.boundingBox())!.x).toBeGreaterThan(
    channelBox.x + channelBox.width
  );
  const original = page.getByRole("link", { name: /^Source$/ });
  for (const detail of [page.getByText("1.2K views"), original])
    expect(
      Math.abs((await centerY(detail)) - (await centerY(channel)))
    ).toBeLessThan(6);
  const originalBox = (await original.boundingBox())!;
  expect(originalBox.x + originalBox.width).toBeLessThanOrEqual(430);
});

test("a streamed video links to its original page", async ({ page }) => {
  await mockStream(page);
  await page.goto(WATCH);
  const original = page.getByRole("link", { name: /^Source$/ });
  await expect(original).toHaveAttribute("href", STREAM_URL);
  await expect(original).toHaveAttribute("target", "_blank");
});

test("a streamed video's menu copies its Horde address, or the one it came from", async ({
  page,
  context,
  baseURL,
}) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  await mockStream(page);
  await page.goto(WATCH);
  const copied = async (item: string) => {
    await page.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitem", { name: item, exact: true }).click();
    await expect(page.getByText("Link copied").last()).toBeVisible();
    return page.evaluate(() => navigator.clipboard.readText());
  };
  const link = new URL(await copied("Copy link"));
  expect(link.origin + link.pathname).toBe(`${baseURL}/watch`);
  expect(link.searchParams.get("url")).toBe(STREAM_URL);
  // Named after YouTube when it is a YouTube video.
  await expect.poll(() => copied("Copy source link")).toBe(STREAM_URL);

  await page.goto(link.href);
  await expect(
    page.getByRole("heading", { name: META.title, level: 1 })
  ).toBeVisible();
});

test("stream details leave length and resolution to the player", async ({
  page,
}) => {
  await mockStream(page);
  await page.goto(WATCH);
  const details = page
    .getByRole("link", { name: "Test Channel" })
    .locator("xpath=ancestor::div[1]");
  await expect(details).toContainText("1.2K views");
  await expect(details).not.toContainText("10:00");
  await expect(details).not.toContainText(/\d{3,4}p/);
});

test("a not-downloaded video shows when it was posted, with the date on hover", async ({
  page,
}) => {
  await mockStream(page);
  await page.goto(WATCH);
  const details = page
    .getByRole("link", { name: "Test Channel" })
    .locator("xpath=ancestor::div[1]");
  const date = details.getByText("3d ago", { exact: true });
  await expect(date).toBeVisible();
  const day = await page.evaluate(
    (iso) =>
      new Date(iso).toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      }),
    POSTED
  );
  await expect(date).toHaveAttribute("title", day);
});

test("the channel link on a stream reached from a search opens the channel", async ({
  page,
}) => {
  await mockStream(page);
  await page.goto(WATCH);
  const channelLink = page.getByRole("link", { name: "Test Channel" });
  await expect(channelLink).toBeVisible();
  // Searching goes to the results; Back returns to the stream with the query
  // still set, as after opening a result.
  await (await openSearchBox(page)).fill("ridge");
  await expect(page).toHaveURL("/?q=ridge");
  await page.goBack();

  await channelLink.click();
  await expect(page).toHaveURL(/\?channel=Test%20Channel/);
  await expect(page.getByPlaceholder("Search this channel")).toBeVisible();
  for (const box of await page
    .getByPlaceholder("Search", { exact: true })
    .all()) {
    await expect(box).toHaveValue("");
  }
});

test("a channel first met on a stream opens with its videos and Subscribe", async ({
  page,
}) => {
  await mockStream(page);
  const channelUrl = "https://www.youtube.com/@testchannel";
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({ json: { ...META, channel_url: channelUrl } })
  );
  await page.route(/\/api\/channels\/feed\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no feed", code: "x" } })
  );
  await page.goto(WATCH);
  const asked = page.waitForRequest(
    (r) =>
      r.url().includes("/api/channels/feed?") &&
      new URL(r.url()).searchParams.get("url") === channelUrl
  );
  await page.getByRole("link", { name: "Test Channel" }).click();
  await asked;
  await expect(
    page.getByRole("button", { name: "Subscribe", exact: true })
  ).toBeVisible();
  await expect(page.getByText("Channel feed unavailable")).toHaveCount(0);
});

test("when a stream ends, the next part of its series comes up next", async ({
  page,
}) => {
  await mockStream(page);
  const NEXT_URL = "https://www.youtube.com/watch?v=part0000003";
  const asked: string[] = [];
  await page.route(/\/api\/preview\/next-part\?/, (route) => {
    asked.push(new URL(route.request().url()).searchParams.get("url") ?? "");
    return route.fulfill({
      json: {
        entry: {
          id: "part0000003",
          url: NEXT_URL,
          title: "Ridge at dusk #3",
          channel: "Test Channel",
          in_library: false,
        },
        reason: "ridge at dusk 3 follows 2",
        numbered: true,
      },
    });
  });
  await page.goto(WATCH);
  const video = page.locator("video").first();
  await expect(video).toBeAttached();
  await video.evaluate((el) => el.dispatchEvent(new Event("ended")));

  await expect(page.getByText(/^Playing next/)).toBeVisible();
  await expect(page.getByText("Ridge at dusk #3")).toBeVisible();
  await expect(page.getByText("Next part · not downloaded")).toBeVisible();
  expect(asked).toEqual([STREAM_URL]);
});

test("a channel's next upload that is no numbered part is not called the next part", async ({
  page,
}) => {
  await mockStream(page);
  await page.route(/\/api\/preview\/next-part\?/, (route) =>
    route.fulfill({
      json: {
        entry: {
          id: "song0000002",
          url: "https://www.youtube.com/watch?v=song0000002",
          title: "Another Song (Official Video)",
          channel: "Test Channel",
          in_library: false,
        },
        reason: "same series: official video",
        numbered: false,
      },
    })
  );
  await page.goto(WATCH);
  const video = page.locator("video").first();
  await expect(video).toBeAttached();
  await video.evaluate((el) => el.dispatchEvent(new Event("ended")));

  const overlay = page.getByText(/^Playing next/).locator("xpath=..");
  await expect(overlay).toContainText("Another Song (Official Video)");
  await expect(overlay).toContainText("Not downloaded");
  await expect(overlay).not.toContainText("Next part");
});

test("the next video's card fits a phone's picture, and Escape or playing on stops it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockStream(page);
  await page.route(/\/api\/preview\/next-part\?/, (route) =>
    route.fulfill({
      json: {
        entry: {
          id: "ridge000002",
          url: "https://www.youtube.com/watch?v=ridge000002",
          title:
            "Ridge at dusk #2: the long way down to the old lake in the fog",
          channel: "Test Channel",
          in_library: false,
          thumbnail_url: "/icon-512.png",
        },
        reason: "ridge at dusk 2 follows 1",
        numbered: true,
      },
    })
  );
  await page.goto(WATCH);
  const video = page.locator("video").first();
  await expect(video).toBeAttached();
  const fire = (type: string) =>
    video.evaluate((el, type) => el.dispatchEvent(new Event(type)), type);
  const next = page.getByText(/^Playing next/);
  // The stream without media is tried again for a while, which counts as
  // playing on.
  const end = () =>
    expect(async () => {
      await fire("ended");
      await expect(next).toBeVisible({ timeout: 1000 });
    }).toPass();

  await end();
  const scrim = await page.locator(".ui-up-next-scrim").boundingBox();
  for (const control of [
    page.getByRole("button", { name: "Play now" }),
    page.getByRole("button", { name: "Cancel" }),
    page.getByRole("switch", { name: "Autoplay related" }),
  ]) {
    const box = await control.boundingBox();
    expect(box!.y).toBeGreaterThan(scrim!.y);
    expect(box!.y + box!.height).toBeLessThan(scrim!.y + scrim!.height);
  }
  await page.keyboard.press("Escape");
  await expect(next).toHaveCount(0);

  await end();
  await fire("play");
  await expect(next).toHaveCount(0);
});

test("when a stream with no next part ends, a related video comes up next", async ({
  page,
}) => {
  const related = (id: string, title: string, extra = {}) => ({
    id,
    url: `https://www.youtube.com/watch?v=${id}`,
    title,
    channel: "Other Channel",
    in_library: false,
    youtube_watched: false,
    ...extra,
  });
  await mockStream(page, [
    related("live0000001", "Live right now", { live_status: "is_live" }),
    related("rel00000001", "Valley at dawn"),
  ]);
  await page.route(/\/api\/preview\/next-part\?/, (route) =>
    route.fulfill({ json: { entry: null, reason: null } })
  );
  await page.goto(WATCH);
  const video = page.locator("video").first();
  await expect(video).toBeAttached();
  await video.evaluate((el) => el.dispatchEvent(new Event("ended")));

  // A live broadcast is skipped for the next video along.
  await expect(page.getByText(/^Playing next/)).toBeVisible();
  const overlay = page.getByText(/^Playing next/).locator("xpath=..");
  await expect(overlay).toContainText("Valley at dawn");
  await expect(overlay).toContainText("Not downloaded");
  await expect(overlay).not.toContainText("Next part");
});

test("a stream's AI is hidden when the server does not support it", async ({
  page,
}) => {
  await enableAi(page);
  const state = await mockStream(page);
  state.supported = false;
  // Absence only means something once the page knows AI is on and has read the
  // stream's AI state.
  const aiRead = page.waitForResponse(/\/api\/preview\/ai\?/);
  const statusRead = page.waitForResponse(/\/api\/ai\/status$/);
  await page.goto(WATCH);
  await Promise.all([aiRead, statusRead]);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Summary", exact: true })
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Generate chapters" })
  ).toHaveCount(0);
});

test("related videos of a stream mark downloaded ones and link to the right page", async ({
  page,
}) => {
  const list = await page.request.get("/api/videos?limit=500");
  const library = (await list.json()).items.find(
    (v: { title: string }) => v.title === "Harbor Lights"
  );
  const related = [
    {
      id: "lib1",
      url: "https://video.example.test/watch?v=lib1",
      title: "Harbor Lights",
      duration: 90,
      thumbnail_url: null,
      channel: "Test Channel",
      in_library: true,
      video_id: library.id,
    },
    {
      id: "rem1",
      url: "https://video.example.test/watch?v=rem1",
      title: "Not yet downloaded clip",
      duration: 75,
      thumbnail_url: "https://i.ytimg.com/vi/rem1/mqdefault.jpg",
      channel: "Other Channel",
      in_library: false,
      video_id: null,
    },
  ];
  await mockStream(page, related);
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "More like this" })
  ).toBeVisible();

  const downloaded = page.getByRole("link", { name: /Harbor Lights/ }).first();
  await expect(downloaded).toHaveAttribute("href", `/watch/${library.id}`);
  // The item for a video already in the library says so.
  await expect(page.getByText("Downloaded", { exact: true })).toBeVisible();

  const remote = page.getByRole("link", { name: /Not yet downloaded clip/ });
  const href = (await remote.getAttribute("href")) ?? "";
  const target = new URL(href, "http://x.test");
  expect(target.pathname).toBe("/watch");
  expect(target.searchParams.get("url")).toBe(
    "https://video.example.test/watch?v=rem1"
  );
  expect(target.searchParams.get("channel")).toBe("Other Channel");
  await expect(remote.getByText("Downloaded", { exact: true })).toHaveCount(0);

  await downloaded.click();
  await expect(page).toHaveURL(new RegExp(`/watch/${library.id}$`));
});

test("related videos beside the player are rows of one height with 16:9 thumbnails", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "phones show related videos as cards under the video");
  const list = await page.request.get("/api/videos?limit=500");
  const library = (await list.json()).items.find(
    (v: { title: string }) => v.title === "Harbor Lights"
  );
  const entry = (id: string, title: string, extra = {}) => ({
    id,
    url: `https://video.example.test/watch?v=${id}`,
    title,
    duration: 75,
    thumbnail_url: `https://i.ytimg.com/vi/${id}/mqdefault.jpg`,
    channel: "A channel with a fairly long name",
    in_library: false,
    video_id: null,
    view_count: 1234567,
    published_at: POSTED,
    ...extra,
  });
  const long =
    "A very long related video title that wraps over many lines in the narrow sidebar column";
  await mockStream(page, [
    entry("short001", "Short"),
    entry("long0001", long),
    // The most lines a row can have: long title, channel, live and downloaded.
    entry("both0001", long, {
      live_status: "is_live",
      in_library: true,
      video_id: library.id,
    }),
    entry("nochan01", long, { channel: null, duration: null }),
  ]);
  await page.goto(WATCH);
  const rows = page.locator("aside [data-horde='related-item']");
  await expect(rows).toHaveCount(4);
  // The Text size setting, medium and XL.
  for (const scale of ["1", "1.25"]) {
    await page.evaluate(
      (s) => document.documentElement.style.setProperty("--ui-text-scale", s),
      scale
    );
    const boxes = await rows.evaluateAll((els) =>
      els.map((el) => {
        const [thumb, text] = Array.from(el.children, (child) =>
          child.getBoundingClientRect()
        );
        return {
          height: el.getBoundingClientRect().height,
          ratio: thumb.width / thumb.height,
          // The text's box cuts what is longer than it is.
          textFits: Array.from(el.querySelectorAll("a, p, p span")).every(
            (t) => t.getBoundingClientRect().bottom <= text.bottom + 0.5
          ),
        };
      })
    );
    for (const box of boxes) {
      expect(box.height).toBeCloseTo(boxes[0].height, 0);
      expect(box.ratio).toBeCloseTo(16 / 9, 1);
      expect(box.textFits, `text size ${scale}`).toBe(true);
    }
  }
  // The live and downloaded marks still show, on the line of its facts.
  const both = rows.nth(2);
  await expect(both.getByText("Live now")).toBeVisible();
  await expect(both.getByText("Downloaded", { exact: true })).toBeVisible();
});

/** Related videos `from` up to `to`, none of them downloaded. */
const relatedRange = (from: number, to: number) =>
  Array.from({ length: to - from }, (_, i) => ({
    id: `rel${from + i}`,
    url: `https://video.example.test/watch?v=rel${from + i}`,
    title: `Related video ${from + i}`,
    duration: 75,
    thumbnail_url: null,
    channel: "Other Channel",
    in_library: false,
    video_id: null,
    view_count: 23000,
    published_at: POSTED,
  }));

/** Three pages of related videos; the second is refused `failures` times. */
async function mockRelatedPages(page: Page, failures = 0) {
  const asked: (string | null)[] = [];
  await page.route(/\/api\/preview\/related\?/, (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    asked.push(cursor);
    if (cursor === "two" && failures > 0) {
      failures -= 1;
      return route.fulfill({
        status: 502,
        json: { detail: "no answer", code: "x" },
      });
    }
    const [from, next] =
      cursor === "three"
        ? [48, null]
        : cursor === "two"
          ? [24, "three"]
          : [0, "two"];
    // Ranked again since the first page: one of its videos comes back.
    const again = cursor === "two" ? relatedRange(3, 4) : [];
    return route.fulfill({
      json: {
        items: [...again, ...relatedRange(from, from + 24)],
        next_cursor: next,
      },
    });
  });
  return asked;
}

test("a stream's related videos go on for as long as you scroll", async ({
  page,
}) => {
  await mockStream(page);
  const asked = await mockRelatedPages(page);
  await page.goto(WATCH);
  const items = page.locator("[data-horde='related-item']:visible");
  await expect(items.first()).toBeVisible();
  // Not all at once: the last page waits until you get there.
  expect(asked).not.toContain("three");
  await expect(async () => {
    await items.last().scrollIntoViewIfNeeded();
    await expect(items).toHaveCount(72, { timeout: 500 });
  }).toPass({ timeout: 10_000 });
  expect(asked).toEqual([null, "two", "three"]);
});

test("a stream's list does not come before the downloads of the same video", async ({
  page,
}) => {
  // The page changes from the stream to its download once that is there.
  const list = await page.request.get("/api/videos?limit=500");
  const library = (await list.json()).items;
  const named = (title: string) =>
    library.find((v: { title: string }) => v.title === title);
  const video = named("Harbor Lights");
  const url = "https://www.youtube.com/watch?v=harbor00001";
  await mockStream(page, [
    {
      ...relatedRange(0, 1)[0],
      id: "harbor00001",
      title: "Harbor Lights",
      in_library: true,
      video_id: video.id,
    },
    ...relatedRange(1, 5),
  ]);
  await page.route(new RegExp(`/api/videos/${video.id}$`), async (route) => {
    const response = await route.fetch();
    return route.fulfill({
      response,
      json: { ...(await response.json()), source_url: url },
    });
  });
  await page.route(/\/api\/comments\/youtube\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "none", code: "x" } })
  );
  let answer = () => {};
  const held = new Promise<void>((resolve) => (answer = resolve));
  let asked = false;
  await page.route(
    new RegExp(`/api/videos/${video.id}/related`),
    async (route) => {
      asked = true;
      await held;
      return route.fulfill({ json: [named("Aurora Drift")] });
    }
  );
  await page.goto(`/watch?url=${encodeURIComponent(url)}&channel=Test`);
  const streamed = page.getByRole("link", { name: /Related video 2/ });
  await expect(streamed).toBeVisible();
  await page
    .getByRole("link", { name: /Harbor Lights/ })
    .first()
    .click();
  await expect(page).toHaveURL(new RegExp(`/watch/${video.id}$`));
  await expect.poll(() => asked).toBe(true);
  await expect(streamed).toHaveCount(0);
  answer();
  await expect(page.getByRole("link", { name: /Aurora Drift/ })).toBeVisible();
  await expect(streamed).toBeVisible();
});

test("theater: a stream's related videos go on as well", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "phones have no theater");
  await page.addInitScript(() =>
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ playbackMode: "theater" })
    )
  );
  await mockStream(page);
  await mockRelatedPages(page);
  await page.goto(WATCH);
  await expect(page.locator("[data-horde='related-under']")).toBeVisible();
  const items = page.locator("[data-horde='related-item']:visible");
  await expect(async () => {
    await items.last().scrollIntoViewIfNeeded();
    await expect(items).toHaveCount(72, { timeout: 500 });
  }).toPass({ timeout: 10_000 });
});

test("a page of related videos that does not load is asked for again on request", async ({
  page,
}) => {
  await mockStream(page);
  const asked = await mockRelatedPages(page, 1);
  await page.goto(WATCH);
  const items = page.locator("[data-horde='related-item']:visible");
  await expect(items).toHaveCount(24);
  await items.last().scrollIntoViewIfNeeded();
  const again = page.getByRole("button", { name: "Try again" });
  await expect(again).toBeVisible();
  // Not over and over by itself while the end of the list is in view.
  await page.waitForTimeout(500);
  expect(asked).toEqual([null, "two"]);
  await again.click();
  await expect(items.nth(47)).toBeAttached();
});

test("related videos say how many views they have and when they were posted", async ({
  page,
}) => {
  await mockStream(page, relatedRange(0, 1));
  await page.goto(WATCH);
  const item = page.locator("[data-horde='related-item']:visible");
  await expect(item.getByText("23K views")).toBeVisible();
  await expect(item.getByText("3d ago")).toBeVisible();
  await expect(item.getByText("1:15")).toBeVisible();
});

test("hovering a not-downloaded related video warms it", async ({
  page,
  isMobile,
}) => {
  test.skip(isMobile, "hover is a pointer feature");
  const rem1 = "https://video.example.test/watch?v=rem1";
  await mockStream(page, [
    {
      id: "rem1",
      url: rem1,
      title: "Not yet downloaded clip",
      duration: 75,
      thumbnail_url: null,
      channel: "Other Channel",
      in_library: false,
      video_id: null,
    },
  ]);
  // Registered after mockStream, so these answer first.
  const meta: Record<string, number> = {};
  const manifest: Record<string, number> = {};
  const urlOf = (request: Request) =>
    new URL(request.url()).searchParams.get("url") ?? "";
  await page.route(/\/api\/preview\/meta\?/, (route) => {
    const url = urlOf(route.request());
    meta[url] = (meta[url] ?? 0) + 1;
    return route.fulfill({ json: { ...META, source_url: url } });
  });
  await page.route(/\/api\/preview\/manifest\?/, (route) => {
    const url = urlOf(route.request());
    manifest[url] = (manifest[url] ?? 0) + 1;
    return route.fulfill({
      status: 404,
      json: { detail: "no media", code: "x" },
    });
  });
  await page.goto(WATCH);

  await page
    .locator("aside [data-horde='related-item']")
    .filter({ hasText: "Not yet downloaded clip" })
    .hover();
  await expect.poll(() => meta[rem1] ?? 0).toBe(1);
  await expect.poll(() => manifest[rem1] ?? 0).toBe(1);
});

test("a not-downloaded related video can be queued and played from the queue", async ({
  page,
}) => {
  await mockStream(page, [
    {
      id: "rem1",
      url: "https://video.example.test/watch?v=rem1",
      title: "Not yet downloaded clip",
      duration: 75,
      thumbnail_url: "https://i.ytimg.com/vi/rem1/mqdefault.jpg",
      channel: "Other Channel",
      in_library: false,
      video_id: null,
    },
  ]);
  await page.goto(WATCH);
  // The sidebar row (desktop) or the card (phone) holds the queue button.
  const item = page
    .locator("[data-horde='related-item']")
    .filter({ hasText: "Not yet downloaded clip" })
    .first();
  await item.hover();
  await item.getByTitle("Add to queue").click();
  // Adding does not open it, and the button acknowledges the click.
  await expect(page).toHaveURL(WATCH);
  await expect(item.getByTitle("Add to queue")).toHaveText("Queued");

  const queue = page.getByText(/^Up next \(1\)$/).locator("xpath=../..");
  await expect(queue.getByText("Not yet downloaded clip")).toBeVisible();
  await expect(queue.getByText(/Not downloaded/)).toBeVisible();

  await queue.getByRole("button", { name: /Not yet downloaded clip/ }).click();
  await expect(page).toHaveURL(/\/watch\?url=.*rem1/);
  await expect(page.getByText(/^Up next/)).toHaveCount(0);
});

test("related videos of a stream show as a grid on a narrow screen", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 800 });
  await mockStream(page, [
    {
      id: "rem1",
      url: "https://video.example.test/watch?v=rem1",
      title: "Not yet downloaded clip",
      duration: 75,
      thumbnail_url: null,
      channel: "Other Channel",
      in_library: false,
      video_id: null,
    },
  ]);
  await page.goto(WATCH);
  await expect(
    page.getByRole("link", { name: /Not yet downloaded clip/ })
  ).toBeVisible();
});

test("without captions a stream offers neither a summary nor chapters", async ({
  page,
}) => {
  await enableAi(page);
  const state = await mockStream(page);
  state.has_captions = false;
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Summary", exact: true })
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Generate chapters" })
  ).toHaveCount(0);
});

test("a member without the AI grant sees related videos but no stream AI", async ({
  page: adminPage,
  browser,
  baseURL,
}) => {
  // Every seeded account has use_ai, so take it away in the auth state.
  const context = await contextAs(browser, baseURL, "member");
  const page = await context.newPage();
  await page.route(/\/api\/auth\/state$/, async (route) => {
    const response = await route.fetch();
    const json = await response.json();
    if (json.user) {
      json.user.permissions = (json.user.permissions ?? []).filter(
        (p: string) => p !== "use_ai"
      );
    }
    await route.fulfill({ response, json });
  });
  let aiRequests = 0;
  // Settings are admin-only; the member's page just needs a reachable backend.
  await enableAi(page, adminPage);
  await mockStream(page, [
    {
      id: "rem1",
      url: "https://video.example.test/watch?v=rem1",
      title: "Not yet downloaded clip",
      duration: 75,
      thumbnail_url: null,
      channel: "Other Channel",
      in_library: false,
      video_id: null,
    },
  ]);
  page.on("request", (r) => {
    if (/\/api\/preview\/ai/.test(r.url())) aiRequests += 1;
  });
  await page.goto(WATCH);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: /Not yet downloaded clip/ })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Summary", exact: true })
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Generate chapters" })
  ).toHaveCount(0);
  expect(aiRequests).toBe(0);
  await context.close();
});

test("a chapter request for one stream does not show as busy or failed on the next", async ({
  page,
}) => {
  const A = "https://www.youtube.com/watch?v=aaaaaaaaaaa";
  const B = "https://www.youtube.com/watch?v=bbbbbbbbbbb";
  const metaFor = (id: string, url: string, title: string) => ({
    ...META,
    id,
    title,
    source_url: url,
    description: "no stamps",
  });
  const empty = (id: string) => ({
    youtube_id: id,
    supported: true,
    summary: null,
    summary_model: null,
    summary_cost: null,
    chapters: [],
    has_captions: null,
    expires_at: null,
  });
  const urlOf = (r: { request(): Request }) =>
    new URL(r.request().url()).searchParams.get("url");
  await enableAi(page);
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json:
        urlOf(route) === A
          ? metaFor("aaaaaaaaaaa", A, "Video A")
          : metaFor("bbbbbbbbbbb", B, "Video B"),
    })
  );
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (r) =>
    r.fulfill({ status: 404, json: { detail: "x", code: "x" } })
  );
  await page.route(/\/api\/preview\/ai\?/, (route) =>
    route.fulfill({
      json: empty(urlOf(route) === A ? "aaaaaaaaaaa" : "bbbbbbbbbbb"),
    })
  );
  let release: () => void = () => {};
  const gate = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/preview\/ai\/chapters$/, async (route) => {
    await gate;
    return route.fulfill({
      status: 502,
      json: { detail: "A failed", code: "x" },
    });
  });
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({
      json: {
        items:
          urlOf(route) === A
            ? [
                {
                  id: "bbbbbbbbbbb",
                  url: B,
                  title: "Video B",
                  duration: 5,
                  thumbnail_url: null,
                  channel: "C",
                  in_library: false,
                  video_id: null,
                },
              ]
            : [],
        next_cursor: null,
      },
    })
  );

  await page.goto(`/watch?url=${encodeURIComponent(A)}`);
  await expect(
    page.getByRole("heading", { name: "Video A", level: 1 })
  ).toBeVisible();
  await page.getByRole("button", { name: "Generate chapters" }).click();
  await expect(page.getByRole("button", { name: "Generating…" })).toBeVisible();

  await page.getByRole("link", { name: /Video B/ }).click();
  await expect(
    page.getByRole("heading", { name: "Video B", level: 1 })
  ).toBeVisible();
  // B has nothing in flight: its button is idle, not A's "Generating…".
  await expect(
    page.getByRole("button", { name: "Generate chapters" })
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Generating…" })).toHaveCount(
    0
  );

  // A's request now fails; B must not show A's error.
  release();
  await page.waitForTimeout(500);
  await expect(page.getByText("A failed")).toHaveCount(0);
});

test("a live broadcast offers no chapters or caption-based AI", async ({
  page,
}) => {
  await enableAi(page);
  const state = await mockStream(page);
  state.chapters = [{ start_sec: 0, title: "Saved AI chapter" }];
  // The newest route wins: this broadcast is live, with stamps in its text.
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        ...META,
        is_live: true,
        description: "0:00 Opening\n2:00 Main event",
      },
    })
  );
  const aiRead = page.waitForResponse(/\/api\/preview\/ai\?/);
  const statusRead = page.waitForResponse(/\/api\/ai\/status$/);
  await page.goto(WATCH);
  await Promise.all([aiRead, statusRead]);
  await expect(
    page.getByRole("heading", { name: "Ridge at dusk", level: 1 })
  ).toBeVisible();
  await expect(page.getByRole("button", { name: /Opening/ })).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /Saved AI chapter/ })
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Summary", exact: true })
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Generate chapters" })
  ).toHaveCount(0);
});

test("a stream YouTube refused can be tried again, a private one cannot", async ({
  page,
}) => {
  await mockStream(page);
  let refusal: { kind: string; why: string } | null = {
    kind: "bot",
    why: "YouTube is refusing this server for now (bot check).",
  };
  let asked = 0;
  await page.route(/\/api\/preview\/meta\?/, (route) => {
    asked += 1;
    if (!refusal) return route.fallback();
    return route.fulfill({
      status: 400,
      json: {
        detail: `Could not load preview: ${refusal.why}`,
        code: "extract_failed",
        extra: { error_kind: refusal.kind },
      },
    });
  });
  await page.goto(WATCH);
  const retry = page.getByRole("button", { name: "Retry", exact: true });
  await expect(page.getByText(/refusing this server for now/)).toBeVisible();
  await retry.click();
  await expect.poll(() => asked).toBe(2);
  await expect(page.getByText(/refusing this server for now/)).toBeVisible();

  refusal = null;
  await retry.click();
  await expect(
    page.getByRole("heading", { name: META.title, level: 1 })
  ).toBeVisible();

  // Asking again does not change what is private.
  refusal = { kind: "cookies", why: "This looks like a private video." };
  await page.goto(`${WATCH}&again=1`);
  await expect(page.getByText(/This looks like a private video/)).toBeVisible();
  await expect(retry).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Back" })).toBeVisible();
});
