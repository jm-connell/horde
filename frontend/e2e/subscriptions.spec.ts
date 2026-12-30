import { expect, openNav, test } from "./fixtures";

function card(page: import("@playwright/test").Page, name: string) {
  return page
    .getByRole("list", { name: "Subscriptions" })
    .getByRole("listitem")
    .filter({ hasText: name });
}

test("adding a channel by handle subscribes and can turn on auto-download", async ({
  page,
}) => {
  await page.goto("/");
  await openNav(page, "Subscriptions");
  await expect(
    page.getByRole("heading", { name: "Subscriptions", level: 1 })
  ).toBeVisible();

  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("@e2enewchannel");
  await page.getByRole("switch", { name: "Download new uploads" }).click();
  await page
    .getByRole("button", { name: "Quality of new uploads: 1080p" })
    .click();
  await page.getByRole("option", { name: "720p" }).click();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  await expect(
    page.getByText(/new uploads will download by themselves/)
  ).toBeVisible();

  const row = card(page, "e2enewchannel");
  await expect(row.getByText("Auto 720p", { exact: true })).toBeVisible();
});

test("on a phone the add box is level with the page and its hint fits", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto("/subscriptions");
  const title = page.getByRole("heading", { name: "Subscriptions", level: 1 });
  const box = page.getByLabel("Find a YouTube channel: name, link or @handle");
  expect((await box.boundingBox())!.x).toBe((await title.boundingBox())!.x);
  await box.evaluate((el: HTMLInputElement) => (el.value = el.placeholder));
  expect(
    await box.evaluate((el) => el.scrollWidth - el.clientWidth)
  ).toBeLessThanOrEqual(0);
});

test("Settings opens the channel's settings over the page", async ({
  page,
}) => {
  await page.goto("/subscriptions");
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("@e2esheetchannel");
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  const row = card(page, "e2esheetchannel");
  await row
    .getByRole("button", { name: /^Settings for .*e2esheetchannel$/ })
    .click();

  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  await expect(sheet).toBeVisible();
  await expect(page).toHaveURL(/\/subscriptions$/);
  await expect(
    sheet.getByRole("heading", { name: "Automatic downloads" })
  ).toBeVisible();

  // Unsubscribing in the sheet takes the card off the page.
  await sheet
    .getByRole("switch", { name: "Subscribe to this channel" })
    .click();
  await sheet.getByRole("button", { name: "Close channel settings" }).click();
  await expect(sheet).toBeHidden();
  await expect(card(page, "e2esheetchannel")).toHaveCount(0);
});

test("the arrow keys go through the channels found, as in the search bar", async ({
  page,
}) => {
  await page.route(/\/api\/channels\/search\?/, (route) =>
    route.fulfill({
      json: {
        results: ["Pottery One", "Pottery Two", "Pottery Three"].map(
          (name, i) => ({
            name,
            url: `https://www.youtube.com/@e2epottery${i}`,
            thumbnail_url: null,
            subscriber_count: 1000 * (i + 1),
          })
        ),
      },
    })
  );
  await page.goto("/subscriptions");
  const box = page.getByLabel("Find a YouTube channel: name, link or @handle");
  const hit = (name: string) =>
    page.getByRole("list", { name: "Channels found" }).getByRole("button", {
      name: new RegExp(name),
    });
  await box.fill("pottery");
  await expect(hit("Pottery Three")).toBeVisible();
  await box.press("ArrowDown");
  await expect(hit("Pottery One")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await expect(box).toBeFocused();
  for (let i = 0; i < 4; i += 1) await page.keyboard.press("ArrowDown");
  await expect(hit("Pottery Three")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(box).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  // Chosen: the box has it, and the focus, so Enter subscribes.
  await expect(box).toHaveValue("Pottery Two");
  await expect(box).toBeFocused();
  await expect(
    page.getByRole("group", { name: "Found: Pottery Two" })
  ).toBeVisible();
});

test("a channel that downloads for everyone is listed apart", async ({
  page,
}) => {
  // Auto-download is server-wide: set it without subscribing.
  const saved = await page.request.put("/api/channels/autodownload", {
    headers: { "X-Horde-Request": "1" },
    data: {
      url: "https://www.youtube.com/@e2eeveryone",
      channel: "e2eeveryone",
      enabled: true,
      previous_mode: "none",
      quality_preset: "720p",
      include_completed_streams: false,
    },
  });
  expect(saved.ok()).toBeTruthy();
  await page.goto("/subscriptions");
  const others = page.getByRole("list", { name: "Downloading for everyone" });
  const row = others.getByRole("listitem").filter({ hasText: "e2eeveryone" });
  await expect(row.getByText("Auto 720p", { exact: true })).toBeVisible();
  // Found in the box it is not offered again: that would change nothing.
  const box = page.getByLabel("Find a YouTube channel: name, link or @handle");
  await box.fill("@e2eeveryone");
  await expect(
    page.getByText("New uploads of this channel are downloaded already.")
  ).toBeVisible();
  await expect(
    page.getByRole("switch", { name: "Download new uploads" })
  ).toHaveCount(0);
  await box.fill("");
  await row.getByRole("button", { name: "Subscribe" }).click();
  await expect(card(page, "e2eeveryone")).toBeVisible();
  await expect(others).toHaveCount(0);
});

test("subscribing indexes a big channel for Ask without asking", async ({
  page,
}) => {
  const asked: unknown[] = [];
  await page.route(/\/api\/follows\/ask-index$/, (route) => {
    asked.push(route.request().postDataJSON());
    return route.fulfill({
      json: {
        channel_url: "https://youtube.com/@e2ebigchannel",
        channel_name: "e2ebigchannel",
        video_count: 2400,
        indexed: true,
        already: false,
      },
    });
  });
  await page.goto("/subscriptions");
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("@e2ebigchannel");
  await expect(page.getByLabel(/Index for Ask and search/)).toBeChecked();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  await expect(page.getByText("Indexing e2ebigchannel for Ask")).toBeVisible();
  expect(asked).toEqual([
    { channel_url: "https://youtube.com/@e2ebigchannel" },
  ]);
});

test("unticking Ask indexing subscribes without indexing", async ({ page }) => {
  let asked = 0;
  await page.route(/\/api\/follows\/ask-index$/, (route) => {
    asked += 1;
    return route.abort();
  });
  await page.goto("/subscriptions");
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("@e2enoindex");
  await page.getByLabel(/Index for Ask and search/).uncheck();
  await page.getByRole("button", { name: "Subscribe", exact: true }).click();
  await expect(card(page, "e2enoindex")).toBeVisible();
  expect(asked).toBe(0);
});

test("every card says how many subscribe to its channel", async ({ page }) => {
  // Read from the channel's page, along with its picture.
  await page.route(/\/api\/channels\/avatar\?/, (route) =>
    route.fulfill({
      json: {
        url: null,
        subscriber_count: route.request().url().includes("e2esubcount")
          ? 19_500_000
          : 225_000,
      },
    })
  );
  await page.goto("/subscriptions");
  for (const handle of ["e2esubcount", "e2esmallone"]) {
    await page
      .getByLabel("Find a YouTube channel: name, link or @handle")
      .fill(`@${handle}`);
    await page.getByLabel(/Index for Ask and search/).uncheck();
    await page.getByRole("button", { name: "Subscribe", exact: true }).click();
    await expect(card(page, handle)).toBeVisible();
  }
  await expect(card(page, "e2esubcount")).toContainText("19.5M subscribers");
  await expect(card(page, "e2esmallone")).toContainText("225K subscribers");
});

test("pictures the server knows come with the list, not one by one", async ({
  page,
}) => {
  const asked: string[] = [];
  await page.route(/\/api\/channels\/avatar\?/, (route) => {
    asked.push(decodeURIComponent(route.request().url()));
    return route.fulfill({ json: { url: null, subscriber_count: 900 } });
  });
  await page.route(/\/api\/channels\/subscriptions$/, (route) =>
    route.fulfill({
      json: {
        items: ["known", "unread"].map((name) => ({
          channel_url: `https://youtube.com/@${name}`,
          channel_name: name,
          following: true,
          autodownload: false,
          video_count: 0,
          subscriber_count: name === "known" ? 71_000 : null,
          avatar_url: name === "known" ? "/icon-192.png" : null,
        })),
        next_cursor: null,
      },
    })
  );
  await page.goto("/subscriptions");
  await expect(card(page, "known")).toContainText("71K subscribers");
  await expect(card(page, "known").locator("img")).toBeVisible();
  await expect(card(page, "unread")).toContainText("900 subscribers");
  expect(asked.filter((url) => url.includes("@known"))).toEqual([]);
});

test("typing a name searches YouTube and shows the pick before subscribing", async ({
  page,
}) => {
  const searched: string[] = [];
  await page.route(/\/api\/channels\/search\?/, (route) => {
    searched.push(new URL(route.request().url()).searchParams.get("q") ?? "");
    return route.fulfill({
      json: {
        results: [
          {
            name: "Glaze Lab",
            url: "https://www.youtube.com/@e2eglazelab",
            thumbnail_url: null,
            subscriber_count: 312_000,
          },
          {
            name: "Glaze Lab Shorts",
            url: "https://www.youtube.com/@e2eglazeshorts",
            thumbnail_url: null,
            subscriber_count: 900,
          },
        ],
      },
    });
  });
  await page.goto("/subscriptions");
  const subscribe = page
    .locator("form")
    .getByRole("button", { name: "Subscribe", exact: true });
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("glaze lab");
  // Nothing is picked yet, so there is nothing to subscribe to.
  await expect(subscribe).toBeDisabled();
  const found = page.getByRole("list", { name: "Channels found" });
  await expect(found.getByRole("button")).toHaveCount(2);
  await expect(found.getByText("312K subs")).toBeVisible();
  expect(searched).toEqual(["glaze lab"]);

  await found.getByRole("button", { name: /^Glaze Lab 312K subs$/ }).click();
  await expect(found).toHaveCount(0);
  const pick = page.getByRole("group", { name: "Found: Glaze Lab" });
  await expect(pick.getByText("312K subscribers")).toBeVisible();
  await expect(
    page.getByRole("switch", { name: /Index for Ask and search/ })
  ).toBeChecked();
  await expect(subscribe).toBeEnabled();
  await subscribe.click();
  await expect(card(page, "Glaze Lab")).toBeVisible();
  // The box is ready for the next one.
  await expect(
    page.getByLabel("Find a YouTube channel: name, link or @handle")
  ).toHaveValue("");
});

test("a link that is not a channel says so and cannot be subscribed", async ({
  page,
}) => {
  await page.route(/\/api\/follows\/preview\?/, (route) =>
    route.fulfill({
      status: 404,
      json: {
        detail: "No YouTube channel found there",
        code: "channel_not_found",
      },
    })
  );
  await page.goto("/subscriptions");
  await page
    .getByLabel("Find a YouTube channel: name, link or @handle")
    .fill("@e2edoesnotexist");
  await expect(page.getByText("No YouTube channel found there.")).toBeVisible();
  await expect(
    page.locator("form").getByRole("button", { name: "Subscribe", exact: true })
  ).toBeDisabled();
});

test("typing a channel you already have narrows the list to it", async ({
  page,
}) => {
  for (const [handle, name] of [
    ["@e2epotterywheel", "Pottery Wheel"],
    ["@e2etrailnotes", "Trail Notes"],
  ]) {
    const saved = await page.request.put("/api/follows", {
      headers: { "X-Horde-Request": "1" },
      data: {
        channel_url: `https://www.youtube.com/${handle}`,
        channel_name: name,
      },
    });
    expect(saved.ok()).toBeTruthy();
  }
  await page.route(/\/api\/channels\/search\?/, (route) =>
    route.fulfill({ json: { results: [] } })
  );
  await page.goto("/subscriptions");
  const list = page.getByRole("list", { name: "Subscriptions" });
  const box = page.getByLabel("Find a YouTube channel: name, link or @handle");
  await expect(card(page, "Trail Notes")).toBeVisible();

  await box.fill("pottery");
  await expect(card(page, "Pottery Wheel")).toBeVisible();
  await expect(card(page, "Trail Notes")).toHaveCount(0);
  await expect(list.getByRole("listitem")).toHaveCount(1);
  await expect(
    page.getByRole("status").filter({
      hasText: "Showing 1 channel you already have matching “pottery”",
    })
  ).toBeVisible();

  // A pasted link to the same channel finds it too.
  await box.fill("https://www.youtube.com/@e2etrailnotes/videos");
  await expect(card(page, "Trail Notes")).toBeVisible();
  await expect(list.getByRole("listitem")).toHaveCount(1);

  // A channel you do not have leaves the whole list in view.
  await box.fill("something new entirely");
  await expect(card(page, "Pottery Wheel")).toBeVisible();
  await expect(card(page, "Trail Notes")).toBeVisible();

  await box.fill("");
  await expect(card(page, "Pottery Wheel")).toBeVisible();
  await expect(card(page, "Trail Notes")).toBeVisible();
});

test("a subscribed channel with no downloads opens its YouTube feed", async ({
  page,
}) => {
  // No video of this channel is in the library: the follow row is the only
  // place its YouTube URL is known, which is where a video's Back link lands.
  const saved = await page.request.put("/api/follows", {
    headers: { "X-Horde-Request": "1" },
    data: {
      channel_url: "https://www.youtube.com/@e2efollowed",
      channel_name: "E2E Followed",
    },
  });
  expect(saved.ok()).toBeTruthy();
  const feedUrls: (string | null)[] = [];
  await page.route(/\/api\/channels\/feed\?/, (route) => {
    const url = new URL(route.request().url()).searchParams.get("url");
    feedUrls.push(url);
    return route.fulfill({
      json: {
        channel: "E2E Followed",
        channel_url: url,
        entries: [],
        has_more: false,
      },
    });
  });
  await page.route(/\/api\/live\/channel\?/, (route) =>
    route.fulfill({ json: { live: null } })
  );
  try {
    await page.goto("/?channel=E2E%20Followed");
    await expect(
      page.getByRole("heading", { name: "E2E Followed", level: 1 })
    ).toBeVisible();
    await expect(page.getByText("Channel feed unavailable")).toHaveCount(0);
    await expect
      .poll(() => feedUrls.includes("https://youtube.com/@e2efollowed"))
      .toBe(true);
  } finally {
    await page.request.delete(
      "/api/follows?channel_url=https%3A%2F%2Fyoutube.com%2F%40e2efollowed",
      { headers: { "X-Horde-Request": "1" } }
    );
  }
});
