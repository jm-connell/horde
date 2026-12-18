import type { Page, Route } from "@playwright/test";
import { expect, test } from "./fixtures";
import { expectNoSeriousViolations } from "./axe";

/**
 * Live chat beside a broadcast that is live now. The broadcast, its playlists
 * and its chat are mocked; nothing reaches YouTube.
 */

const ID = "livechat001";
const STREAM_URL = `https://www.youtube.com/watch?v=${ID}`;
const T0 = 1_763_740_800_000;

function message(id: string, text: string, offset = T0) {
  return {
    id,
    offset_ms: offset,
    kind: "text",
    author: "Viewer",
    badges: [],
    runs: [{ text }],
  };
}

function chatPage(
  items: unknown[],
  extra: Partial<{
    removed: string[];
    earliest_ms: number;
    cutoff_ms: number;
    status: string;
  }> = {}
) {
  return {
    status: "ok",
    items,
    removed: [],
    next_after: items.length,
    earliest_ms: T0 - 60_000,
    cutoff_ms: T0,
    ...extra,
  };
}

/** A live broadcast whose chat answers each read with the next of `answers`. */
async function openLive(
  page: Page,
  answers: ((route: Route) => Promise<void>)[]
) {
  const reads: string[] = [];
  await page.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: ID,
        title: "On air now",
        channel: "Test Channel",
        channel_url: null,
        description: "",
        duration: null,
        thumbnail_url: null,
        source_url: STREAM_URL,
        library_video_id: null,
        subtitles: [],
        available_presets: [],
        view_count: 10,
        is_live: true,
      },
    })
  );
  await page.route(/\/api\/live\/[^/]+\/(master|v|seg)\b/, (route) =>
    route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(
    /\/api\/preview\/(manifest|stream|subtitles|related)\?/,
    (route) =>
      route.fulfill({ status: 404, json: { detail: "no media", code: "x" } })
  );
  await page.route(new RegExp(`/api/live/${ID}/chat\\?`), async (route) => {
    reads.push(new URL(route.request().url()).search);
    const answer = answers[Math.min(reads.length - 1, answers.length - 1)];
    await answer(route);
  });
  await page.goto(`/watch?url=${encodeURIComponent(STREAM_URL)}`);
  return reads;
}

const json = (body: unknown) => (route: Route) => route.fulfill({ json: body });

function chatLog(page: Page) {
  return page.getByRole("log", { name: "Live chat messages" });
}

test("a live stream shows its live chat, asked at the moment being watched", async ({
  page,
}) => {
  const reads = await openLive(page, [
    json(chatPage([message("a", "hello live")])),
  ]);
  await expect(chatLog(page)).toContainText("hello live");
  await expect(page.getByRole("region", { name: "Live chat" })).toBeVisible();
  expect(reads[0]).toContain("behind_ms=");
  expect(reads[0]).toContain("after=0");
  // It keeps reading, after the last message it has.
  await expect.poll(() => reads.length).toBeGreaterThan(1);
  expect(reads[1]).toContain("after=1");
});

test("messages that arrive together come in a few at a time, not in one jump", async ({
  page,
}) => {
  const burst = Array.from({ length: 20 }, (_, n) =>
    message(`b${n}`, `burst ${n}`)
  );
  await openLive(page, [
    json(chatPage([message("a", "first")])),
    json({ ...chatPage(burst), next_after: 21 }),
    json({ ...chatPage([]), next_after: 21 }),
  ]);
  await expect(chatLog(page)).toContainText("first");
  // Count the rows each time the list changes.
  await chatLog(page).evaluate((el) => {
    const counts: number[] = [];
    (window as unknown as { chatCounts: number[] }).chatCounts = counts;
    new MutationObserver(() =>
      counts.push(el.querySelectorAll("[data-id]").length)
    ).observe(el, { childList: true, subtree: true });
  });
  await expect(chatLog(page).locator("[data-id]")).toHaveCount(21);
  const counts = await page.evaluate(
    () => (window as unknown as { chatCounts: number[] }).chatCounts
  );
  const steps = counts.map((c, i) => c - (i ? counts[i - 1] : 1));
  // A few at a time (more when a slow machine runs late), never all 20 at
  // once, and over many steps.
  expect(Math.max(...steps)).toBeLessThanOrEqual(5);
  expect(steps.filter((s) => s > 0).length).toBeGreaterThanOrEqual(5);
});

test("new messages glide in: rows on screen never jump a whole line", async ({
  page,
}) => {
  // A full list (old messages drop off the top as new ones come), then more.
  const full = Array.from({ length: 300 }, (_, n) =>
    message(`f${n}`, `earlier ${n}`)
  );
  const more = Array.from({ length: 8 }, (_, n) =>
    message(`n${n}`, `newer ${n}`)
  );
  await openLive(page, [
    json({ ...chatPage(full), next_after: 300 }),
    json({ ...chatPage(more), next_after: 308 }),
    json({ ...chatPage([]), next_after: 308 }),
  ]);
  const log = chatLog(page);
  await expect(log).toContainText("earlier 299");
  // Follow one row on screen frame by frame while the new ones arrive, and
  // how far the list is from the newest message.
  const watch = log.evaluate((el) => {
    const row = el.querySelector("[data-id='f299']") as HTMLElement;
    const lineHeight = row.getBoundingClientRect().height;
    const frames: { top: number; gap: number }[] = [];
    return new Promise<{
      lineHeight: number;
      frames: { top: number; gap: number }[];
    }>((done) => {
      const frame = () => {
        frames.push({
          top: row.getBoundingClientRect().top,
          gap: el.scrollHeight - el.scrollTop - el.clientHeight,
        });
        if (el.querySelector("[data-id='n7']") && frames.length > 30) {
          done({ lineHeight, frames });
        } else requestAnimationFrame(frame);
      };
      requestAnimationFrame(frame);
    });
  });
  const { lineHeight, frames } = await watch;
  expect(frames[0].top - frames[frames.length - 1].top).toBeGreaterThan(
    lineHeight * 4
  );
  // A snap moves a whole line and lands on the newest message in one frame.
  // The glide never does: each frame covers part of the way, however slow
  // the machine (which only makes the parts bigger).
  const snaps = frames.filter(
    (f, i) =>
      i > 0 && frames[i - 1].top - f.top >= lineHeight * 0.9 && f.gap < 1
  );
  expect(snaps).toHaveLength(0);
  // And it settles at the newest message.
  await expect
    .poll(() =>
      log.evaluate((el) => el.scrollHeight - el.scrollTop - el.clientHeight)
    )
    .toBeLessThan(2);
});

/**
 * Count how often the watch page itself renders, through React's devtools
 * hook (a production build reports its commits to it too). Install before
 * the page loads; `start` once it is on screen, then `count`.
 */
async function watchPageRenders(page: Page) {
  await page.addInitScript(() => {
    type Fiber = {
      type: unknown;
      flags: number;
      child: Fiber | null;
      sibling: Fiber | null;
      return: Fiber | null;
      stateNode: unknown;
    };
    const state = {
      type: null as unknown,
      last: null as Fiber | null,
      count: 0,
      find(top: Fiber | null): Fiber | null {
        const stack = top ? [top] : [];
        while (stack.length) {
          const f = stack.pop()!;
          if (f.type === state.type) return f;
          if (f.sibling) stack.push(f.sibling);
          if (f.child) stack.push(f.child);
        }
        return null;
      },
    };
    const w = window as unknown as Record<string, unknown>;
    w.__watchPageRenders = state;
    w.__REACT_DEVTOOLS_GLOBAL_HOOK__ = {
      supportsFiber: true,
      isDisabled: false,
      renderers: new Map(),
      inject: () => 1,
      checkDCE: () => {},
      onScheduleFiberRoot: () => {},
      onCommitFiberUnmount: () => {},
      onPostCommitFiberRoot: () => {},
      onCommitFiberRoot: (_id: number, root: { current: Fiber }) => {
        if (!state.type) return;
        const fiber = state.find(root.current);
        // A render swaps in the other fiber of the pair and marks it as
        // having done work (PerformedWork, 1); a skip leaves the same one.
        if (fiber && fiber !== state.last && fiber.flags & 1) state.count += 1;
        state.last = fiber;
      },
    };
  });
  return {
    start: () =>
      page.evaluate(() => {
        const fiberOf = (el: Element) =>
          (el as unknown as Record<string, unknown>)[
            Object.keys(el).find((k) => k.startsWith("__reactFiber$"))!
          ] as { type: unknown; return: unknown } | undefined;
        // The page's outermost element is the watch page's own.
        const el = document.querySelector(
          "main div[class*='transition-[margin-top]']"
        )!;
        const page = (fiberOf(el) as { return: { type: unknown } }).return;
        const container = document.getElementById("root")!;
        const hostRoot = (container as unknown as Record<string, unknown>)[
          Object.keys(container).find((k) => k.startsWith("__reactContainer$"))!
        ] as { stateNode: { current: unknown } };
        const state = (window as unknown as Record<string, unknown>)
          .__watchPageRenders as {
          type: unknown;
          last: unknown;
          count: number;
          find: (f: unknown) => unknown;
        };
        state.type = page.type;
        state.last = state.find(hostRoot.stateNode.current);
        state.count = 0;
        return state.last !== null;
      }),
    count: () =>
      page.evaluate(
        () =>
          (
            (window as unknown as Record<string, unknown>)
              .__watchPageRenders as { count: number }
          ).count
      ),
  };
}

test("showing messages one by one does not render the watch page again", async ({
  page,
}) => {
  const renders = await watchPageRenders(page);
  const burst = Array.from({ length: 20 }, (_, n) =>
    message(`b${n}`, `burst ${n}`)
  );
  await openLive(page, [
    json(chatPage([message("a", "first")])),
    json({ ...chatPage([]), next_after: 1 }),
    json({ ...chatPage(burst), next_after: 21 }),
    json({ ...chatPage([]), next_after: 21 }),
  ]);
  await expect(chatLog(page)).toContainText("first");
  expect(await renders.start()).toBe(true);
  await expect(chatLog(page).locator("[data-id]")).toHaveCount(21);
  // Twenty messages come out over a second, a few at a time: the panel
  // shows each step, and the page around the player (with the comments,
  // description and related videos) stays as it was. (Something else, such
  // as the related videos arriving, may render it once or twice; each step
  // rendering it, as it once did, came to 14.)
  const count = await renders.count();
  expect(count).toBeLessThanOrEqual(3);
});

test("a message deleted on YouTube disappears", async ({ page }) => {
  await openLive(page, [
    json(chatPage([message("a", "spam spam"), message("b", "nice")])),
    json(chatPage([], { removed: ["a"] })),
  ]);
  await expect(chatLog(page)).toContainText("spam spam");
  await expect(chatLog(page)).not.toContainText("spam spam");
  await expect(chatLog(page)).toContainText("nice");
});

test("chat older than Horde holds says so", async ({ page }) => {
  await openLive(page, [
    json(chatPage([], { earliest_ms: T0, cutoff_ms: T0 - 3_600_000 })),
  ]);
  await expect(
    page.getByText(/Chat from before \d\d:\d\d isn't available\./)
  ).toBeVisible();
});

test("a broadcast without chat shows no panel", async ({ page }) => {
  const reads = await openLive(page, [
    json({
      status: "none",
      items: [],
      removed: [],
      next_after: 0,
      earliest_ms: null,
      cutoff_ms: T0,
    }),
  ]);
  await expect.poll(() => reads.length).toBeGreaterThan(0);
  await page.waitForTimeout(2500);
  await expect(page.getByRole("region", { name: "Live chat" })).toHaveCount(0);
  expect(reads).toHaveLength(1);
});

test("live chat passes axe", async ({ page }) => {
  await openLive(page, [json(chatPage([message("a", "hello live")]))]);
  await expect(chatLog(page)).toContainText("hello live");
  await expectNoSeriousViolations(page, "watch a live stream with chat");
});

test("a failed read is tried again without bothering the viewer", async ({
  page,
}) => {
  await openLive(page, [
    (route) =>
      route.fulfill({
        status: 503,
        json: {
          detail: "Could not reach YouTube",
          code: "youtube_unreachable",
        },
      }),
    json(chatPage([message("a", "back again")])),
  ]);
  await expect(chatLog(page)).toContainText("back again");
  await expect(page.getByText("Could not reach YouTube.")).toHaveCount(0);
});
