import {
  CSRF_HEADERS,
  expect,
  openSearchBox,
  test,
  videoCard,
} from "./fixtures";
import type { Locator, Page, Route } from "@playwright/test";
import { expectNoSeriousViolations } from "./axe";

/** The seeded id of the library video called `title`. */
async function videoId(page: Page, title: string): Promise<number> {
  const list = await page.request.get("/api/videos?limit=500");
  const item = (await list.json()).items.find(
    (v: { title: string }) => v.title === title
  );
  return item.id;
}

/** The comment threads shown, in the box they scroll in. */
function threadsOf(panel: Locator): Locator {
  return panel.locator("[data-horde='comment-threads'] > li");
}

/** Scroll the comments box to its end (where more load). */
async function scrollToEnd(panel: Locator) {
  await panel
    .getByLabel("Comment threads")
    .evaluate((box) => (box.scrollTop = box.scrollHeight));
}

test("saved comments show under the video, creator's note first, replies on request", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("heading")).toHaveText("Comments 2.4K");

  // All ten saved threads fit the first page of the box.
  const threads = threadsOf(panel);
  await expect(threads).toHaveCount(10);
  // Each comment's date opens it on YouTube; the panel has no link of its own.
  await expect(panel.getByRole("link", { name: /On YouTube/ })).toHaveCount(0);
  const pinned = threads.first();
  await expect(pinned).toContainText("Pinned");
  await expect(pinned).toContainText("Thanks for watching!");
  // A timestamp in a comment seeks the player, like one in the description.
  await expect(pinned.getByRole("button", { name: "0:42" })).toBeVisible();

  const glue = threads.nth(1);
  await expect(glue).toContainText("120 likes");
  await expect(glue).toContainText("by the creator");
  await expect(glue).not.toContainText("Titebond III");
  await glue.getByRole("button", { name: "2 replies" }).click();
  await expect(
    glue.getByRole("button", { name: "Hide replies" })
  ).toHaveAttribute("aria-expanded", "true");
  await expect(glue).toContainText("Titebond III, clamped overnight.");
  await expect(glue).toContainText("Same here, works great.");

  // Fewer than YouTube's first 100 means there is nothing more to read.
  await scrollToEnd(panel);
  await expect(threads).toHaveCount(10);
  await expect(panel.locator("[data-horde='comments-more']")).toHaveCount(0);
  await expect(panel.getByRole("button", { name: /Show more/ })).toHaveCount(0);
  // The box scrolls on its own, so it takes keyboard focus.
  await expectNoSeriousViolations(page, "comments", "[data-horde='comments']");
});

test("the comments heading sits over the box, like the description's", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const box = panel.locator("[data-horde='comments-box']");
  await expect(box).toBeVisible();
  await expect(box.getByLabel("Comment threads")).toBeVisible();
  const heading = (await panel.getByRole("heading").boundingBox())!;
  expect(heading.y + heading.height).toBeLessThanOrEqual(
    (await box.boundingBox())!.y
  );
});

test("a timestamp in a comment scrolls back up to the player", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const stamp = panel.getByRole("button", { name: "0:42" });
  await stamp.scrollIntoViewIfNeeded();
  // Scroll on past the comments, so the page is well away from the player.
  await page.evaluate(() => window.scrollBy(0, 200));
  expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(0);
  await stamp.click();
  // Soon: the page later shrinks as it settles, which also lands at the top.
  await expect
    .poll(() => page.evaluate(() => window.scrollY), { timeout: 3_000 })
    .toBe(0);
});

test("a timestamp in a comment plays a paused video from there", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThan(0);
  await video.evaluate((v: HTMLVideoElement) => v.pause());
  expect(await video.evaluate((v: HTMLVideoElement) => v.paused)).toBe(true);
  const panel = page.getByRole("region", { name: /Comments/ });
  await panel.getByRole("button", { name: "0:42" }).click();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.paused))
    .toBe(false);
});

test("a library video with nothing saved yet loads its top comments at once", async ({
  page,
}) => {
  const id = await videoId(page, "Cedar Notes");
  await page.route(new RegExp(`/api/videos/${id}/comments$`), async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        status: "pending",
        items: [],
        total_count: null,
        next_limit: null,
      },
    });
  });
  await page.route(
    /\/api\/comments\/youtube\/e2ecedar001\?limit=100$/,
    (route) =>
      route.fulfill({
        json: {
          status: "ok",
          total_count: 2,
          items: [comment("live-a", "Read straight from YouTube")],
          next_limit: null,
        },
      })
  );

  await page.goto(`/watch/${id}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  await expect(panel).toContainText("Read straight from YouTube");
  await expect(panel.getByRole("button", { name: /Load/ })).toHaveCount(0);
});

test("the comments box folds away with its arrow and stays folded", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const toggle = panel.getByRole("button", { name: "Comments 2.4K" });
  await expect(toggle).toHaveAttribute("aria-expanded", "true");
  const threads = threadsOf(panel);
  await expect(threads.first()).toBeVisible();

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  // Folded to no height: still in the page, but nowhere on screen.
  await expect(threads.first()).not.toBeInViewport();

  // Like the description and the summary, the choice is kept.
  await page.reload();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  await expect(threads.first()).not.toBeInViewport();
  await toggle.click();
  await expect(threads.first()).toBeInViewport();
});

test("comments turned off start folded and say so when opened", async ({
  page,
}) => {
  const id = await videoId(page, "Cedar Notes");
  await page.route(new RegExp(`/api/videos/${id}/comments$`), async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        status: "disabled",
        items: [],
        total_count: null,
        next_limit: null,
      },
    });
  });
  await page.goto(`/watch/${id}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const toggle = panel.getByRole("button", { name: "Comments", exact: true });
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  const note = panel.getByText("Comments are turned off for this video.");
  await expect(note).not.toBeInViewport();

  // Fetching them again keeps it folded while the fetch runs.
  const before = await (
    await page.request.get(`/api/videos/${id}/comments`)
  ).json();
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    new RegExp(`/api/videos/${id}/comments/refresh$`),
    async (route) => {
      await held;
      await route.fulfill({
        json: {
          ...before,
          status: "disabled",
          items: [],
          total_count: null,
          next_limit: null,
        },
      });
    }
  );
  const refresh = panel.getByRole("button", { name: "Refresh comments" });
  await refresh.click();
  await expect(refresh).toBeDisabled();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  release();
  await expect(refresh).toBeEnabled();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");

  await toggle.click();
  await expect(note).toBeInViewport();
});

test("a stream whose comments are off never opens on its loading spinner", async ({
  page,
}) => {
  const url = "https://www.youtube.com/watch?v=strmoff0001";
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "strmoff0001",
        title: "Quiet walk",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: 600,
        thumbnail_url: null,
        source_url: url,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 10,
      },
    })
  );
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } })
  );
  let release!: () => void;
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(/\/api\/comments\/youtube\/strmoff0001\?/, async (route) => {
    await held;
    await route.fulfill({
      json: { status: "disabled", total_count: null, items: [] },
    });
  });
  await page.goto(`/watch?url=${encodeURIComponent(url)}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const toggle = panel.getByRole("button", { name: "Comments", exact: true });
  // Still reading from YouTube: folded, not open on a spinner.
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  release();
  await expect(
    panel.getByText("Comments are turned off for this video.")
  ).toBeAttached();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
});

test("a video without a YouTube id has no comments section", async ({
  page,
}) => {
  await page.goto(`/watch/${await videoId(page, "Aurora Drift")}`);
  await expect(
    page.getByRole("heading", { name: "Aurora Drift" })
  ).toBeVisible();
  await expect(page.locator("[data-horde='comments']")).toHaveCount(0);
});

test("library search finds a video through its saved comments", async ({
  page,
}) => {
  await page.goto("/");
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await (await openSearchBox(page)).fill("zeppelin");
  const card = videoCard(page, "Cedar Notes").first();
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Why this video matched" }).hover();
  await expect(page.getByRole("tooltip")).toContainText(
    "In a YouTube comment: “Thanks for watching! The zeppelin bit is at 0:42”"
  );
});

/** A top-level comment as the API returns it. */
function comment(id: string, text: string, replies: unknown[] = []) {
  return {
    id,
    author: `Author ${id}`,
    author_is_uploader: false,
    is_pinned: false,
    is_hearted: false,
    like_count: null,
    text,
    published_at: null,
    replies,
  };
}

test("more comments are read from YouTube, and a failed read keeps what is shown", async ({
  page,
}) => {
  const id = await videoId(page, "Cedar Notes");
  // As if all 100 top comments had been saved: YouTube has more.
  await page.route(new RegExp(`/api/videos/${id}/comments$`), async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...(await response.json()), next_limit: 300 },
    });
  });
  let calls = 0;
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(
    /\/api\/comments\/youtube\/e2ecedar001\?limit=300$/,
    async (route: Route) => {
      calls += 1;
      if (calls === 1) {
        await held;
        return route.fulfill({
          status: 503,
          json: {
            detail: "Could not reach YouTube",
            code: "youtube_unreachable",
          },
        });
      }
      return route.fulfill({
        json: {
          status: "ok",
          total_count: 2400,
          // The first saved one again (skipped), then three new ones.
          items: [
            comment("c-pin", "Thanks for watching!"),
            comment("live-1", "Found this years later"),
            comment("live-2", "Still the best cedar video"),
            comment("live-3", "Part two when?"),
          ],
          next_limit: null,
        },
      });
    }
  );

  await page.goto(`/watch/${id}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const threads = threadsOf(panel);
  const end = panel.locator("[data-horde='comments-more']");
  // All the saved ones, then at the end of the box a read from YouTube.
  await expect(threads).toHaveCount(10);
  await scrollToEnd(panel);
  await expect(
    panel.getByRole("status").filter({ hasText: "Loading more comments" })
  ).toBeAttached();
  await expect(end).toHaveCount(0);
  release();
  await expect(panel.getByRole("status")).toHaveText(
    "Could not reach YouTube; try again later."
  );
  await expect(threads).toHaveCount(10);

  await panel.getByRole("button", { name: "Try again" }).click();
  await expect(threads).toHaveCount(13);
  await expect(threads.last()).toContainText("Part two when?");
  await expect(panel.getByRole("button", { name: "Try again" })).toHaveCount(0);
  await expect(end).toHaveCount(0);
});

test("a streamed video loads its comments right away and keeps replies on the next step", async ({
  page,
}) => {
  const url = "https://www.youtube.com/watch?v=strm0000001";
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "strm0000001",
        title: "Streamed walk",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: 600,
        thumbnail_url: null,
        source_url: url,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 10,
      },
    })
  );
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } })
  );
  const reply = { ...comment("t-1.a", "Agreed!"), replies: [] };
  await page.route(
    /\/api\/comments\/youtube\/strm0000001\?limit=100$/,
    (route) =>
      route.fulfill({
        json: {
          status: "ok",
          total_count: 900,
          items: [comment("t-1", "What a view", [reply])],
          next_limit: 300,
        },
      })
  );
  await page.route(
    /\/api\/comments\/youtube\/strm0000001\?limit=300$/,
    (route) =>
      route.fulfill({
        json: {
          status: "ok",
          total_count: 900,
          items: [comment("t-1", "What a view"), comment("t-2", "Lovely")],
          next_limit: null,
        },
      })
  );

  await page.goto(`/watch?url=${encodeURIComponent(url)}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  // They load on their own: nothing to click first.
  await expect(
    panel.getByRole("button", { name: "Load comments" })
  ).toHaveCount(0);
  const threads = threadsOf(panel);
  await expect(threads.first()).toContainText("What a view");
  await scrollToEnd(panel);
  await expect(threads).toHaveCount(2);
  // The longer list has no replies; the first read's stay with their thread.
  await threads.first().getByRole("button", { name: "1 reply" }).click();
  await expect(threads.first()).toContainText("Agreed!");
});

test("a live broadcast has no comments section and reads none", async ({
  page,
}) => {
  const url = "https://www.youtube.com/watch?v=live0000001";
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "live0000001",
        title: "Live from the ridge",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: null,
        thumbnail_url: null,
        source_url: url,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 10,
        is_live: true,
      },
    })
  );
  await page.route(/\/api\/preview\/(manifest|stream|subtitles)\?/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(/\/api\/preview\/related\?/, (route) =>
    route.fulfill({ json: { items: [], next_cursor: null } })
  );
  // YouTube keeps a broadcast's talk in its live chat, not in comments.
  let commentReads = 0;
  await page.route(/\/api\/comments\/youtube\//, (route) => {
    commentReads += 1;
    return route.fulfill({
      json: { status: "disabled", total_count: null, items: [] },
    });
  });
  await page.goto(`/watch?url=${encodeURIComponent(url)}`);
  await expect(
    page.getByRole("heading", { name: "Live from the ridge", level: 1 })
  ).toBeVisible();
  await expect(page.locator("[data-horde='comments']")).toHaveCount(0);
  expect(commentReads).toBe(0);
});

test("the refresh button fetches and saves the comments again", async ({
  page,
}) => {
  const id = await videoId(page, "Cedar Notes");
  const saved = await (
    await page.request.get(`/api/videos/${id}/comments`)
  ).json();
  let refreshed = 0;
  await page.route(
    new RegExp(`/api/videos/${id}/comments/refresh$`),
    async (route) => {
      expect(route.request().method()).toBe("POST");
      expect(route.request().headers()["x-horde-request"]).toBeTruthy();
      refreshed += 1;
      await route.fulfill({
        json: {
          ...saved,
          total_count: 2500,
          items: [comment("fresh-1", "A new top comment"), ...saved.items],
        },
      });
    }
  );

  await page.goto(`/watch/${id}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  const button = panel.getByRole("button", { name: "Refresh comments" });
  await expect(button).toHaveAttribute("title", /^Refresh comments \(saved /);
  await button.click();
  await expect(threadsOf(panel).first()).toContainText("A new top comment");
  await expect(panel.getByRole("heading")).toHaveText("Comments 2.5K");
  expect(refreshed).toBe(1);
});

test("with comments off there is no comments section", async ({ page }) => {
  const off = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { comments_enabled: false },
  });
  expect(off.ok()).toBe(true);
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  await expect(
    page.getByRole("heading", { name: "Cedar Notes" })
  ).toBeVisible();
  await expect(page.locator("[data-horde='comments']")).toHaveCount(0);
});

test("saved comments are kept when comments go off, and can then be deleted", async ({
  page,
}) => {
  await page.goto("/settings?tab=library");
  const setting = page.locator("[data-setting='comments']");
  const toggle = setting.getByRole("switch", { name: "Comments" });
  const remove = setting.getByRole("button", { name: "Delete saved comments" });
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  await expect(setting).toContainText(
    /Saved comments take [\d.]+ (KB|MB) \(12 comments of 1 video\)\. Turn comments off to delete them\./
  );
  await expect(remove).toBeDisabled();

  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "false");
  // Off keeps them: nothing is deleted until asked.
  await expect(setting).toContainText("12 comments of 1 video");
  await remove.click();
  const dialog = page.getByRole("dialog", { name: "Delete saved comments?" });
  await expect(dialog).toContainText("12 comments saved for 1 video");
  await dialog.getByRole("button", { name: "Delete comments" }).click();
  await expect(setting).toContainText("No comments are saved.");
  await expect(remove).toBeDisabled();

  // On again, the video has nothing saved (it is fetched afresh).
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-checked", "true");
  const id = await videoId(page, "Cedar Notes");
  const saved = await (
    await page.request.get(`/api/videos/${id}/comments`)
  ).json();
  expect(saved.items).toEqual([]);
});

test("theater: related videos sit beside the comments, then across the width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() => {
    if (sessionStorage.getItem("horde-e2e-theater")) return;
    sessionStorage.setItem("horde-e2e-theater", "1");
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ playbackMode: "theater" })
    );
  });
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  await expect(threadsOf(panel)).toHaveCount(10);
  const beside = page.locator("[data-horde='related-beside'] > *");
  await expect(beside.first()).toBeVisible();
  const comments = (await panel.boundingBox())!;
  const count = await beside.count();
  for (let i = 0; i < count; i++) {
    const card = (await beside.nth(i).boundingBox())!;
    // In the column to the right of the comments, reaching no more than
    // half a card past them and the actions under them.
    expect(card.x).toBeGreaterThan(comments.x + comments.width);
    expect(card.y + card.height).toBeLessThanOrEqual(
      comments.y + comments.height + 80 + card.height / 2
    );
  }
  // The comments no longer span the page.
  expect(comments.width).toBeLessThan(1440 * 0.75);
  // One grid: a card beside the comments is the size of the cards under
  // them, in their last column.
  const grid = page.locator("[data-horde='related-under']");
  await expect(grid.locator("> *").first()).toBeVisible();
  const first = (await beside.first().boundingBox())!;
  const under = (await grid.locator("> *").first().boundingBox())!;
  const gridBox = (await grid.boundingBox())!;
  expect(Math.abs(first.width - under.width)).toBeLessThan(1);
  expect(
    Math.abs(first.x + first.width - (gridBox.x + gridBox.width))
  ).toBeLessThan(1);
});

test("theater: a long list of comments ends level with the cards beside it", async ({
  page,
}) => {
  // Reported: the cards beside stopped short of a full comments box, a hole
  // up to half a card tall. The comments scroll, so they take up the rest.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.addInitScript(() => {
    if (sessionStorage.getItem("horde-e2e-theater")) return;
    sessionStorage.setItem("horde-e2e-theater", "1");
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ playbackMode: "theater" })
    );
  });
  const id = await videoId(page, "Cedar Notes");
  await page.route(new RegExp(`/api/videos/${id}/comments$`), async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        items: Array.from({ length: 20 }, (_, i) =>
          comment(`long-${i}`, `Comment number ${i} about the cedar`)
        ),
        next_limit: null,
      },
    });
  });
  await page.goto(`/watch/${id}`);
  const panel = page.getByRole("region", { name: /Comments/ });
  await expect(threadsOf(panel)).toHaveCount(20);
  const box = panel.getByLabel("Comment threads");
  const beside = page.locator("[data-horde='related-beside'] > *");
  await expect(beside.first()).toBeVisible();
  // The comments and the actions under them, beside the cards.
  const column = panel.locator("xpath=..");
  const gap = async () => {
    const main = (await column.boundingBox())!;
    const last = (await beside.last().boundingBox())!;
    return Math.abs(last.y + last.height - (main.y + main.height));
  };
  await expect.poll(gap).toBeLessThan(2);
  // Still a box that scrolls, not one padded past its comments.
  expect(await box.evaluate((el) => el.scrollHeight > el.clientHeight)).toBe(
    true
  );

  // Folded and opened again, it lines up again.
  const toggle = panel.getByRole("button", { name: /Comments/ });
  await toggle.click();
  await expect(beside).toHaveCount(0);
  await toggle.click();
  await expect(beside.first()).toBeVisible();
  await expect.poll(gap).toBeLessThan(2);
});

test("related videos keep loading more after the page switches to theater", async ({
  page,
}) => {
  // Review finding: the list's "load more" watched the element it first saw,
  // and the theater layout puts the end of the list somewhere else.
  await page.setViewportSize({ width: 1440, height: 900 });
  const id = await videoId(page, "Cedar Notes");
  const list = await (await page.request.get("/api/videos?limit=500")).json();
  const base = list.items[0];
  const offsets: number[] = [];
  await page.route(new RegExp(`/api/videos/${id}/related\\?`), (route) => {
    const offset = Number(
      new URL(route.request().url()).searchParams.get("offset")
    );
    offsets.push(offset);
    route.fulfill({
      json: Array.from({ length: 8 }, (_, i) => ({
        ...base,
        id: 90_000 + offset + i,
        title: `Related ${offset + i}`,
      })),
    });
  });
  await page.goto(`/watch/${id}`);
  await expect(
    page.getByText("Related 0", { exact: true }).first()
  ).toBeVisible();
  await page.waitForTimeout(500);
  const before = offsets.length;
  await page.locator("body").press("t");
  await page.evaluate(() =>
    window.scrollTo(0, document.documentElement.scrollHeight)
  );
  await expect.poll(() => offsets.length).toBeGreaterThan(before);
});

test("a half-typed edit survives turning theater on and off", async ({
  page,
}) => {
  // Review finding: theater moved the actions beside the related videos, a
  // new place in the page, so an open edit started over from the saved title.
  await page.setViewportSize({ width: 1440, height: 900 });
  const list = await (await page.request.get("/api/videos?limit=500")).json();
  const base = list.items[0];
  await page.route(/\/api\/videos\/\d+\/related\?/, (route) =>
    route.fulfill({
      json: Array.from({ length: 4 }, (_, i) => ({
        ...base,
        id: 90_000 + i,
        title: `Related ${i}`,
      })),
    })
  );
  await page.goto(`/watch/${await videoId(page, "Cedar Notes")}`);
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: "Edit details" }).click();
  const title = page.getByLabel("Title", { exact: true });
  await title.fill("Cedar Notes, retitled");
  await title.blur();

  const beside = page.locator("[data-horde='related-beside']");
  await page.locator("body").press("t");
  await expect(beside).toBeVisible();
  await expect(title).toHaveValue("Cedar Notes, retitled");
  await page.locator("body").press("t");
  await expect(beside).toBeHidden();
  await expect(title).toHaveValue("Cedar Notes, retitled");
});
