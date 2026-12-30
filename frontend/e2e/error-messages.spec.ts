import { expect, test, videoCard } from "./fixtures";

// A refused request carries the server's own sentence; the page has to show it
// instead of a generic failure.

test("refusing to delete the last administrator shows the server's reason in a toast", async ({
  page,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit admin", exact: true }).click();
  await page.getByRole("button", { name: "Delete user" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Delete your own account?",
  });
  await dialog.getByRole("button", { name: "Delete my account" }).click();

  await expect(
    page.getByRole("alert").filter({
      hasText: "This is the last administrator and cannot be deleted",
    })
  ).toBeVisible();
  // The account is still there.
  await expect(page.getByRole("button", { name: "Close" })).toBeVisible();
  await expect(page.getByText("Deleted admin")).toHaveCount(0);
});

test("adding a user with a taken name shows the reason next to the form", async ({
  page,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Add a user" }).click();
  await page.getByLabel("Username").fill("member");
  await page.getByLabel("Password", { exact: true }).fill("another-password");
  await page.getByRole("button", { name: "Add user" }).click();
  await expect(
    page.locator("form").getByRole("alert").filter({ hasText: "already taken" })
  ).toBeVisible();
  await expect(page.getByText("Created member")).toHaveCount(0);
});

test("queueing a link that is already queued says so instead of failing silently", async ({
  page,
}) => {
  await page.goto("/download");
  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill("https://example.invalid/queued-night-drive");
  const download = page.getByRole("button", { name: /^Download( \(|$)/ });
  await expect(download).toBeEnabled();
  await download.click();
  await expect(page.getByText("Already queued")).toBeVisible();
});

test("a library that fails to load says so and offers a retry, not an empty library", async ({
  page,
}) => {
  const videoList = /\/api\/videos(\?.*)?$/;
  await page.route(videoList, (route) =>
    route.fulfill({
      status: 500,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Internal error", code: "internal" }),
    })
  );
  await page.goto("/");
  const failure = page
    .getByRole("alert")
    .filter({ hasText: "Your library could not be loaded" });
  await expect(failure).toBeVisible();
  await expect(page.getByRole("heading", { name: "Get started" })).toHaveCount(
    0
  );
  // Said once, in place: no toast repeating it.
  await expect(page.getByText("Could not load videos.")).toHaveCount(0);

  await page.unroute(videoList);
  await failure.getByRole("button", { name: "Retry" }).click();
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(failure).toHaveCount(0);
});

/** YouTube turned the server away: what a lookup answers until it lets go. */
const refused = (prefix: string) => ({
  status: 400,
  json: {
    detail: `${prefix}: YouTube is refusing this server for now (bot check). Wait a while, then try again.`,
    code: "extract_failed",
    extra: { error_kind: "bot" },
  },
});

test("a link YouTube refused to read can be read again", async ({ page }) => {
  let refusing = true;
  await page.route(/\/api\/downloads\/preview\?/, (route) =>
    refusing ? route.fulfill(refused("Could not read link")) : route.fallback()
  );
  await page.goto("/download");
  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill("https://example.invalid/watch?v=e2eclip");
  await expect(
    page.getByText(/YouTube is refusing this server for now/)
  ).toBeVisible();
  // The provider that Settings shows as connected is not blamed for it.
  await expect(page.getByText(/PO token/)).toHaveCount(0);

  refusing = false;
  await page.locator("form").getByRole("button", { name: "Retry" }).click();
  await expect(page.getByPlaceholder("Auto-detected").first()).toHaveValue(
    "E2E preview clip"
  );
  await expect(page.getByText(/refusing this server/)).toHaveCount(0);
});

test("a channel whose videos could not be listed can be listed again", async ({
  page,
}) => {
  let refusing = true;
  await page.route(/\/api\/downloads\/preview\?/, (route) =>
    route.fulfill({
      json: {
        is_playlist: true,
        title: "Northwind",
        channel: "Northwind",
        channel_url: "https://www.youtube.com/@Northwind",
        available_presets: [],
        preset_sizes: {},
      },
    })
  );
  await page.route(/\/api\/playlists\/preview\?/, (route) =>
    route.fulfill(
      refusing
        ? refused("Could not read playlist")
        : {
            json: {
              title: "Northwind",
              entries: [
                {
                  id: null,
                  url: "https://www.youtube.com/watch?v=n0000000001",
                  title: "Northwind part 1",
                },
              ],
            },
          }
    )
  );
  await page.route(/\/api\/playlists\/estimate$/, (route) =>
    route.fulfill({ json: { sizes: {} } })
  );
  await page.goto("/download");
  await page
    .getByPlaceholder(
      "YouTube link, playlist, channel, etc. (accepts comma-separated links)"
    )
    .fill("https://www.youtube.com/@Northwind");
  await expect(page.getByText(/refusing this server for now/)).toBeVisible();
  refusing = false;
  await page.locator("form").getByRole("button", { name: "Retry" }).click();
  await expect(page.getByText("1 of 1 selected")).toBeVisible();
});
