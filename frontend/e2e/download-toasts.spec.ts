import type { Page, Route } from "@playwright/test";
import { contextAs, CSRF_HEADERS, expect, test, videoCard } from "./fixtures";

type Job = { id: number; status: string; title: string | null };

/** Serve the queue event stream with `frames` on every (re)connect. */
async function streamEvents(page: Page, frames: () => object[]) {
  await page.route("**/api/downloads/events", (route: Route) =>
    route.fulfill({
      status: 200,
      headers: {
        "content-type": "text/event-stream",
        "cache-control": "no-cache",
      },
      body:
        "retry: 300\n\n" +
        frames()
          .map((f) => `data: ${JSON.stringify(f)}\n\n`)
          .join(""),
    })
  );
}

async function seededJobs(page: Page): Promise<Job[]> {
  const res = await page.request.get("/api/downloads");
  expect(res.ok()).toBeTruthy();
  return (await res.json()) as Job[];
}

test("a failure that happened before the page opened is not toasted again", async ({
  page,
}) => {
  const failed = (await seededJobs(page)).find((j) => j.status === "error");
  expect(failed).toBeTruthy();
  // The server replays a finished job's last state for a while after it ends.
  await streamEvents(page, () => [
    {
      job_id: failed!.id,
      status: "error",
      error_kind: "unknown",
      error: "Replayed failure text",
    },
  ]);

  await page.goto("/history");
  await expect(page.getByRole("heading", { name: "History" })).toBeVisible();
  // Several reconnects (retry: 300 ms) replay it; none may toast. A toast
  // dismisses itself, so watch for it appearing at all instead of counting.
  const appeared = await page
    .getByText("Replayed failure text")
    .waitFor({ timeout: 3_000 })
    .then(
      () => true,
      () => false
    );
  expect(appeared).toBe(false);
});

test("a download that fails while the page is open is toasted once", async ({
  page,
}) => {
  const queued = (await seededJobs(page)).find((j) => j.status === "queued");
  expect(queued).toBeTruthy();
  let sent = 0;
  await streamEvents(page, () => {
    sent += 1;
    // First connection: the job is running. Later ones: it failed (replayed).
    return sent === 1
      ? [{ job_id: queued!.id, status: "downloading", progress: 10 }]
      : [
          {
            job_id: queued!.id,
            status: "error",
            error_kind: "unknown",
            error: "Live failure text",
          },
        ];
  });

  await page.goto("/history");
  await expect(page.getByText("Live failure text")).toHaveCount(1, {
    timeout: 10_000,
  });
});

test("a screen reader is told when a download starts and is done, and no more", async ({
  page,
}) => {
  const jobs = await seededJobs(page);
  const queued = jobs.find((j) => j.status === "queued")!;
  const other = { ...queued, id: 90002, title: "Somebody else's", mine: false };
  await page.route(/\/api\/downloads$/, (route) =>
    route.fulfill({ json: [{ ...queued, mine: true }, other] })
  );
  const step = (status: string, progress: number) =>
    [queued.id, other.id].map((job_id) => ({ job_id, status, progress }));
  const steps = [
    step("queued", 0),
    step("downloading", 10),
    step("downloading", 60),
    step("processing", 100),
    step("completed", 100),
  ];
  // One more step at each connection; the last one is replayed at the end.
  let sent = 0;
  await streamEvents(page, () => steps[Math.min(sent++, steps.length - 1)]);
  // Everything any polite live region says, each time it changes.
  await page.addInitScript(() => {
    const said: string[] = [];
    Object.assign(window, { said });
    new MutationObserver((changes) => {
      for (const { target } of changes) {
        const el = target instanceof Element ? target : target.parentElement;
        const text = el?.closest("[aria-live='polite']")?.textContent;
        if (text) said.push(text);
      }
    }).observe(document, {
      subtree: true,
      childList: true,
      characterData: true,
    });
  });
  await page.goto("/history");
  await expect.poll(() => sent, { timeout: 20_000 }).toBeGreaterThan(7);
  const said = await page.evaluate(
    () => (window as unknown as { said: string[] }).said
  );
  expect(said.filter((text) => /download/i.test(text))).toEqual([
    "Download started: Queued night drive",
    "Download finished: Queued night drive",
  ]);
});

test("the fields of a new download and the buttons on a card say what they are for", async ({
  page,
}) => {
  await page.goto("/download");
  await expect(
    page.getByRole("textbox", { name: "Title", exact: true })
  ).toHaveAttribute("placeholder", "Auto-detected");
  await expect(
    page.getByRole("button", { name: "Channel: Auto-detected" })
  ).toBeVisible();

  await page.goto("/");
  await expect(
    videoCard(page, "Kiln fire").getByRole("button", {
      name: "+ Queue: Kiln fire",
      exact: true,
    })
  ).toBeAttached();
});

test("an administrator is told whose download failed", async ({
  page,
  browser,
  baseURL,
}) => {
  const ctx = await contextAs(browser, baseURL, "member");
  const added = await ctx.request.post("/api/downloads", {
    headers: CSRF_HEADERS,
    data: { url: "https://example.com/theirs", quality_preset: "best" },
  });
  expect(added.ok()).toBeTruthy();
  const { id } = (await added.json()) as Job;
  await ctx.close();
  let failed = false;
  await streamEvents(page, () => [
    failed
      ? {
          job_id: id,
          status: "error",
          error_kind: "unknown",
          error: "Their failure text",
        }
      : { job_id: id, status: "downloading", progress: 10 },
  ]);

  const listed = page.waitForResponse("**/api/downloads");
  await page.goto("/history");
  await listed;
  failed = true;
  await expect(
    page.getByText("member’s download: Their failure text")
  ).toBeVisible();
});
