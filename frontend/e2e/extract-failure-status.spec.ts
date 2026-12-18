import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

const NOW = new Date("2026-11-30T02:00:00Z");
const WATCH_URL = "https://www.youtube.com/watch?v=OG_qqunpIWM";

/** Answer `/api/health` with the real payload plus this last extract failure. */
async function withFailure(page: Page, failure: Record<string, unknown>) {
  await page.route("**/api/health", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    await route.fulfill({
      response: res,
      json: {
        ...body,
        youtube: {
          ...body.youtube,
          last_extract_failure: {
            kind: "rate_limit",
            message:
              "Rate limited by the source — wait and retry; avoid bursty extracts. On: youtube.com/watch?v=OG_qqunpIWM",
            at: new Date(NOW.getTime() - 12.5 * 60_000).toISOString(),
            target: "youtube.com/watch?v=OG_qqunpIWM",
            url: WATCH_URL,
            title: "Some clip",
            channel: "Some channel",
            retry_at: null,
            ...failure,
          },
        },
      },
    });
  });
}

test("a rate limit counts down to when Horde retries", async ({ page }) => {
  // Time flows until the page is up (a paused clock stalls loading), then stops.
  await page.clock.install({ time: new Date(NOW.getTime() - 60_000) });
  const retryAt = new Date(NOW.getTime() + (41 * 60 + 52) * 1000);
  await withFailure(page, { retry_at: retryAt.toISOString() });
  await page.goto("/settings?tab=system");
  await expect(page.getByText(/^Retrying in /)).toBeVisible();
  await page.clock.pauseAt(NOW);

  await expect(page.getByText("Retrying in 41:52")).toBeVisible();
  await expect(page.getByText("wait and retry")).toHaveCount(0);
  await page.clock.runFor(1000);
  await expect(page.getByText("Retrying in 41:51")).toBeVisible();
  await page.clock.fastForward("41:51");
  await expect(page.getByText("Retrying now")).toBeVisible();
});

test("without a pause the rate limit says when it happened", async ({
  page,
}) => {
  await page.clock.install({ time: NOW });
  await withFailure(page, {});
  await page.goto("/settings?tab=system");

  await expect(page.getByText("12m ago")).toBeVisible();
  await expect(page.getByText("wait and retry")).toHaveCount(0);
});

test("a countdown to the retry still says when the failure happened", async ({
  page,
}) => {
  await page.clock.install({ time: NOW });
  const retryAt = new Date(NOW.getTime() + (41 * 60 + 52) * 1000);
  await withFailure(page, { retry_at: retryAt.toISOString() });
  await page.goto("/settings?tab=system");

  await expect(page.getByText(/^Retrying in /)).toBeVisible();
  await expect(page.getByText("12m ago")).toBeVisible();
});

test("any failure says when it happened, and the age keeps up", async ({
  page,
}) => {
  await page.clock.install({ time: NOW });
  await withFailure(page, {
    kind: "unknown",
    message: "ERROR: [youtube] QpHySOyP59g: Premieres in 7 minutes",
    target: null,
    url: null,
    title: null,
    channel: null,
  });
  await page.goto("/settings?tab=system");

  await expect(page.getByText("Premieres in 7 minutes")).toBeVisible();
  await expect(page.getByText("12m ago")).toBeVisible();
  await page.clock.runFor(60_000);
  await expect(page.getByText("13m ago")).toBeVisible();
});

test("the failed video is a link, with its title and channel under it", async ({
  page,
}) => {
  await page
    .context()
    .route("https://www.youtube.com/**", (route) =>
      route.fulfill({ contentType: "text/html", body: "<p>video</p>" })
    );
  await withFailure(page, {});
  await page.goto("/settings?tab=system");

  const link = page.getByRole("link", {
    name: "youtube.com/watch?v=OG_qqunpIWM",
  });
  await expect(link).toHaveAttribute("href", WATCH_URL);
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.getByText("Some clip · Some channel")).toBeVisible();

  const popup = page.waitForEvent("popup");
  await link.click();
  expect((await popup).url()).toBe(WATCH_URL);
});
