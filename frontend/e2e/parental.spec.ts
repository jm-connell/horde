import type { Page } from "@playwright/test";
import { ACCOUNTS } from "./accounts";
import {
  channelRow,
  contextAs,
  CSRF_HEADERS,
  expect,
  feedCard,
  settled,
  signInWithForm,
  test,
  videoCard,
} from "./fixtures";

/** Subscribe `who` to a channel nothing was downloaded from. */
async function follow(who: Page, handle: string, name: string) {
  const res = await who.request.put("/api/follows", {
    headers: CSRF_HEADERS,
    data: {
      channel_url: `https://www.youtube.com/@${handle}`,
      channel_name: name,
    },
  });
  expect(res.ok(), await res.text()).toBe(true);
}

/** Limit the member, as the signed-in administrator, to these channels. */
async function limitMember(
  admin: Page,
  channels: { url?: string; name: string }[]
) {
  const users: { id: number; username: string }[] = await (
    await admin.request.get("/api/users")
  ).json();
  const id = users.find((u) => u.username === "member")!.id;
  const res = await admin.request.put(`/api/users/${id}/allowed-channels`, {
    headers: CSRF_HEADERS,
    data: { channels },
  });
  expect(res.ok(), await res.text()).toBe(true);
}

test("an admin limits a member to chosen channels", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  await controls
    .getByRole("switch", { name: "Limit member to chosen channels" })
    .click();
  await controls.getByLabel("Kiln").check();
  await page.getByRole("button", { name: "Save now" }).click();
  await expect(page.getByText("Saved member")).toBeVisible();

  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  try {
    await member.goto("/");
    await expect(videoCard(member, "Kiln fire").first()).toBeVisible();
    // Other channels are gone, and there is no YouTube search to turn on.
    await expect(videoCard(member, "Aurora Drift")).toHaveCount(0);
    await expect(member.getByRole("switch", { name: /YouTube/ })).toHaveCount(
      0
    );
  } finally {
    await ctx.close();
    // Lift it again for the other specs.
    await controls
      .getByRole("switch", { name: "Limit member to chosen channels" })
      .click();
    await page.getByRole("button", { name: "Save now" }).click();
    await expect(page.getByText("Limited", { exact: true })).toHaveCount(0);
  }
});

test("the controls are saved only by hand, and remember the last choice", async ({
  page,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  const toggle = controls.getByRole("switch", {
    name: "Limit member to chosen channels",
  });
  const comments = controls.getByRole("switch", {
    name: "Hide comments and live chat",
  });
  const links = controls.getByRole("switch", {
    name: "Hide links to other sites",
  });
  const save = page.getByRole("button", { name: "Save now" });

  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(save).toBeEnabled();
  // For somebody never limited before, both are hidden unless switched off.
  await expect(comments).toBeChecked();
  await expect(links).toBeChecked();
  await links.click();
  await controls.getByLabel("Kiln").check();
  await expect(save).toBeEnabled();

  await save.click();
  await expect(page.getByText("Saved member")).toBeVisible();
  await expect(save).toBeDisabled();

  // A channel taken out, or a switch, counts only once it is saved, too.
  await controls.getByLabel("Kiln").uncheck();
  await expect(save).toBeEnabled();
  await controls.getByLabel("Kiln").check();
  await expect(save).toBeDisabled();
  await comments.click();
  await expect(save).toBeEnabled();
  await comments.click();
  await expect(save).toBeDisabled();

  // So does a permission, with the same button.
  const notes = page.getByRole("checkbox", { name: /^Edit details/ });
  await notes.click();
  await expect(save).toBeEnabled();
  await notes.click();
  await expect(save).toBeDisabled();

  // And off; on again, the last choice is there, ready to save.
  await toggle.click();
  await save.click();
  await expect(page.getByText("Limited", { exact: true })).toHaveCount(0);
  await page.reload();
  await page.getByRole("button", { name: "Edit member" }).click();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(save).toBeEnabled();
  await expect(controls.getByLabel("Kiln")).toBeChecked();
  await expect(comments).toBeChecked();
  await expect(links).not.toBeChecked();
  await expect(controls.getByText("1 chosen")).toBeVisible();
  await expect(save).toBeEnabled();
});

test("leaving changed controls asks first", async ({ page }) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  const kiln = controls.getByLabel("Kiln");
  await controls.getByRole("switch", { name: /^Limit member/ }).click();
  await kiln.check();
  // Trying out another account type loses nothing.
  await page.getByRole("radio", { name: "Admin" }).click();
  await expect(kiln).toBeHidden();
  await page.getByRole("radio", { name: "Member" }).click();
  await expect(kiln).toBeChecked();
  const question = page.getByRole("dialog", { name: "Discard your changes?" });
  const keep = question.getByRole("button", { name: "Keep editing" });

  const history = page.getByRole("link", { name: "History", exact: true });
  for (const leave of [
    () => page.getByRole("button", { name: "Close", exact: true }).click(),
    () => page.getByRole("button", { name: "Edit viewer" }).click(),
    () => page.goBack(),
    () => history.click(),
  ]) {
    await settled(page, 1);
    await leave();
    await keep.click();
    await expect(question).toHaveCount(0);
    await expect(kiln).toBeChecked();
  }
  await settled(page, 1);
  await history.click();
  await question.getByRole("button", { name: "Discard" }).click();
  await expect(page).toHaveURL(/\/history$/);
  // There to stay, though Back was pressed (and thought better of) before.
  await settled(page);
  await page.evaluate(() => new Promise((done) => setTimeout(done, 300)));
  await expect(page).toHaveURL(/\/history$/);
});

test("a question leaves the page where it was, and Discard finishes going back", async ({
  page,
}) => {
  await page.goto("/history");
  await page.locator('[data-horde="account-menu"]').click();
  await page
    .getByRole("menu", { name: "Account" })
    .getByText("Account settings")
    .click();
  await page.getByRole("button", { name: "Edit member" }).click();
  await page.getByRole("switch", { name: /^Limit member/ }).click();
  const kiln = page.getByLabel("Kiln");
  await kiln.check();
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(300);
  const question = page.getByRole("dialog", { name: "Discard your changes?" });
  await settled(page, 1);
  await page.goBack();
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(question).toHaveCount(0);
  expect(
    Math.abs((await page.evaluate(() => window.scrollY)) - before)
  ).toBeLessThan(5);

  await settled(page, 1);
  await page.goBack();
  await question.getByRole("button", { name: "Discard" }).click();
  await expect(page).toHaveURL(/\/history$/);
});

test("a member can be given a channel nobody downloaded from", async ({
  page,
  browser,
  baseURL,
}) => {
  await follow(page, "nasa", "NASA");
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  await controls
    .getByRole("switch", { name: "Limit member to chosen channels" })
    .click();
  await controls.getByLabel("Find a channel").fill("nasa");
  await controls.getByLabel("NASA").check();
  await controls.getByLabel("Find a channel").fill("nobody");
  await expect(
    controls.getByText("No channel here matches", { exact: false })
  ).toBeVisible();
  await page.getByRole("button", { name: "Save now" }).click();
  await expect(page.getByText("Saved member")).toBeVisible();

  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  const feeds: (string | null)[] = [];
  await member.route(/\/api\/channels\/feed\?/, (route) => {
    const url = new URL(route.request().url()).searchParams.get("url");
    feeds.push(url);
    return route.fulfill({
      json: {
        channel: "NASA",
        channel_url: url,
        entries: [
          {
            id: "nasavideo01",
            url: "https://www.youtube.com/watch?v=nasavideo01",
            title: "Liftoff",
            channel: "NASA",
            channel_url: url,
            in_library: false,
          },
        ],
        has_more: false,
      },
    });
  });
  try {
    await member.goto("/");
    await member.getByRole("button", { name: /NASA/ }).click();
    await expect(feedCard(member, "Liftoff")).toBeVisible();
    expect(new Set(feeds)).toEqual(new Set(["https://youtube.com/@nasa"]));
    // A phone has no list of channels on Home: the way there is a link.
    await member.goto("/");
    await member.getByRole("link", { name: "Your channels" }).click();
    await member
      .getByRole("list", { name: "Subscriptions" })
      .getByRole("link", { name: "NASA" })
      .click();
    await expect(feedCard(member, "Liftoff")).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test("a limited member is told plainly what is not theirs to watch", async ({
  page,
  browser,
  baseURL,
}) => {
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  // Subscribed to while there were no limits.
  await follow(member, "nightfrights", "Night Frights");
  const users: { id: number; username: string }[] = await (
    await page.request.get("/api/users")
  ).json();
  const id = users.find((u) => u.username === "member")!.id;
  const limited = await page.request.put(`/api/users/${id}/allowed-channels`, {
    headers: CSRF_HEADERS,
    data: { channels: [{ name: "Kiln" }] },
  });
  expect(limited.ok(), await limited.text()).toBe(true);

  const feeds: string[] = [];
  member.on("request", (r) => {
    if (r.url().includes("/api/channels/feed")) feeds.push(r.url());
  });
  try {
    await member.goto("/?channel=Night+Frights");
    await expect(
      member.getByText("not one you can watch", { exact: false })
    ).toHaveCount(1);
    await expect(
      member.getByText(/Download a video|no public uploads/)
    ).toHaveCount(0);
    expect(feeds).toEqual([]);
    // Nor is it among the channels on Home.
    await expect(channelRow(member, "Kiln")).toBeVisible();
    await expect(
      member.getByRole("button", { name: /Night Frights/ })
    ).toHaveCount(0);

    await member.goto("/subscriptions");
    await expect(
      member
        .getByRole("list", { name: "Subscriptions" })
        .getByRole("link", { name: "Kiln" })
    ).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test("a channel is ticked however its address is written", async ({ page }) => {
  // Chosen from a subscription; the library writes it as YouTube does.
  await limitMember(page, [
    { url: "https://youtube.com/@kidscraft", name: "Kids Craft" },
  ]);
  await page.route(/\/api\/channels\?.*subscribed/, (route) =>
    route.fulfill({
      json: [
        {
          channel: "Kids Craft",
          channel_url: "https://www.youtube.com/@KidsCraft",
          count: 1,
        },
        { channel: "Kiln", channel_url: null, count: 1 },
      ],
    })
  );
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  await expect(controls.getByLabel("Kiln")).toBeVisible();
  await expect(controls.getByLabel("Kids Craft")).toHaveCount(1);
  await expect(controls.getByLabel("Kids Craft")).toBeChecked();
  const save = page.getByRole("button", { name: "Save now" });
  await expect(save).toBeDisabled();
  await controls.getByLabel("Kids Craft").uncheck();
  await expect(controls.getByText("0 chosen")).toBeVisible();
  await expect(save).toBeEnabled();
  await controls.getByLabel("Kids Craft").check();
  await expect(save).toBeDisabled();
});

test("comments, live chat and links to other sites can be hidden", async ({
  page,
  browser,
  baseURL,
}) => {
  // Limited before there was a choice: nothing is hidden.
  await limitMember(page, [{ name: "Northwind" }]);
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  const list = await page.request.get("/api/videos?limit=500");
  const { id } = (await list.json()).items.find(
    (v: { title: string }) => v.title === "Cedar Notes"
  );
  // Cedar Notes has saved comments; here it is a past stream, too.
  await member.route(new RegExp(`/api/videos/${id}$`), async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        live_status: "was_live",
        description:
          "How the bench was made.\nMore: https://youtu.be/e2ecedar002 and https://example.com/plans",
      },
    });
  });
  await member.route(/\/api\/chat-replay\//, (route) =>
    route.fulfill({
      json: {
        status: "ok",
        items: [
          {
            id: "m1",
            offset_ms: 0,
            kind: "text",
            author: "Viewer",
            badges: [],
            runs: [{ text: "hello chat" }],
          },
        ],
        next_cursor: null,
      },
    })
  );
  const comments = member.getByRole("region", { name: /Comments/ });
  const youtube = member.getByRole("link", { name: /youtu\.be/ });
  const onYoutube = member.getByRole("menuitem", { name: /YouTube/ });
  const other = member.getByRole("link", { name: "https://example.com/plans" });
  const chat = member.getByText("hello chat");
  const showChat = member.getByRole("button", { name: "Show live chat" });
  try {
    await member.goto(`/watch/${id}`);
    await expect(comments).toContainText("Which glue");
    await expect(youtube).toBeVisible();
    await expect(chat).toBeVisible();
    // Hidden by the member, its button brings it back.
    await member.locator("[data-chat-hide]").click();
    await expect(showChat).toBeVisible();
    await member.getByTitle("More actions").click();
    await expect(onYoutube).toBeVisible();

    await page.goto("/account");
    await page.getByRole("button", { name: "Edit member" }).click();
    const controls = page.getByRole("region", {
      name: "Parental controls for member",
    });
    for (const name of [
      "Hide comments and live chat",
      "Hide links to other sites",
    ]) {
      const hide = controls.getByRole("switch", { name });
      await expect(hide).not.toBeChecked();
      await hide.click();
    }
    await page.getByRole("button", { name: "Save now" }).click();
    await expect(page.getByText("Saved member")).toBeVisible();

    const settings = member.waitForResponse(/\/api\/settings$/);
    await member.reload();
    await settings;
    // The page is there, the addresses are not: not as text to copy either.
    await expect(member.getByText("How the bench was made.")).toBeVisible();
    await expect(other).toHaveCount(0);
    await expect(youtube).toHaveCount(0);
    await expect(member.getByText(/youtu\.be|example\.com/)).toHaveCount(0);
    await expect(
      member.getByRole("link", { name: "Source on GitHub" })
    ).toHaveCount(0);
    await expect(comments).toHaveCount(0);
    await expect(chat).toHaveCount(0);
    await expect(showChat).toHaveCount(0);
    await member.getByTitle("More actions").click();
    await expect(
      member.getByRole("menuitem", { name: "Copy link" })
    ).toBeVisible();
    await expect(onYoutube).toHaveCount(0);

    // Nor does another page lead out, the wiki and its links included.
    for (const path of ["/", "/settings?tab=library", "/account"]) {
      await member.goto(path);
      await expect(member.getByRole("main")).not.toBeEmpty();
      await expect(
        member
          .locator('a[target="_blank"], a[href*="/wiki/"]')
          .filter({ visible: true })
      ).toHaveCount(0);
    }
  } finally {
    await ctx.close();
  }
});

test("a channel taken away leaves the page that is open", async ({
  page,
  browser,
  baseURL,
}) => {
  await limitMember(page, [{ name: "Kiln" }, { name: "Northwind" }]);
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  try {
    await member.goto("/");
    await expect(videoCard(member, "Aurora Drift").first()).toBeVisible();
    await limitMember(page, [{ name: "Kiln" }]);
    // Coming back to the app asks who is signed in (at most every 3 s).
    await expect(async () => {
      await member.evaluate(() =>
        document.dispatchEvent(new Event("visibilitychange"))
      );
      await expect(videoCard(member, "Aurora Drift")).toHaveCount(0, {
        timeout: 2_000,
      });
    }).toPass({ timeout: 15_000 });
    await expect(videoCard(member, "Kiln fire").first()).toBeVisible();
  } finally {
    await ctx.close();
  }
});

test.describe("the next account in the same tab", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  async function signIn(
    page: Page,
    who: { username: string; password: string }
  ) {
    await signInWithForm(page, who.username, who.password);
    await expect(page.locator('[data-horde="account-menu"]')).toContainText(
      who.username
    );
  }

  async function signOut(page: Page) {
    await page.locator('[data-horde="account-menu"]').click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(page).toHaveURL(/\/login/);
  }

  test("does not get the queue of the one before", async ({ page }) => {
    await page.goto("/login");
    await signIn(page, ACCOUNTS.admin);
    const card = videoCard(page, "Aurora Drift").first();
    await card.hover();
    await card.getByTitle("Add to queue").first().click({ force: true });
    const queue = page.getByText(/^Up next/i);
    await expect(queue).toBeVisible();
    // It stays with its account.
    await page.reload();
    await expect(queue).toBeVisible();
    await signOut(page);
    await signIn(page, ACCOUNTS.member);
    await expect(videoCard(page, "Kiln fire").first()).toBeVisible();
    await expect(queue).toHaveCount(0);
  });

  test("does not get the page of the one before with Back", async ({
    playwright,
    baseURL,
  }) => {
    // Playwright turns off what keeps a page whole for Back.
    // Its small headless browser never does that.
    const executablePath = process.env.PW_CHROMIUM_EXECUTABLE;
    const browser = await playwright.chromium.launch({
      ...(executablePath ? { executablePath } : { channel: "chromium" }),
      ignoreDefaultArgs: ["--disable-back-forward-cache"],
    });
    try {
      const page = await browser.newPage({ baseURL });
      await page.goto("/login");
      await signIn(page, ACCOUNTS.admin);
      await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
      await page.evaluate(() =>
        window.addEventListener("pageshow", () =>
          sessionStorage.setItem(
            "shown-again",
            String(document.body.offsetHeight > 0)
          )
        )
      );
      await signOut(page);
      await signIn(page, ACCOUNTS.member);
      await page.goBack({ waitUntil: "commit" });
      await expect
        .poll(() =>
          page
            .evaluate(() => sessionStorage.getItem("shown-again"))
            .catch(() => null)
        )
        .toBe("false");
      await expect(page.locator('[data-horde="account-menu"]')).toContainText(
        "member"
      );
    } finally {
      await browser.close();
    }
  });
});
