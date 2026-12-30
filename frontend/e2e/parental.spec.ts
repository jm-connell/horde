import type { Page } from "@playwright/test";
import { ACCOUNTS } from "./accounts";
import {
  channelRow,
  contextAs,
  CSRF_HEADERS,
  expect,
  feedCard,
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
  await controls.getByRole("button", { name: "Save allowed channels" }).click();
  await expect(page.getByText("member can watch 1 channel")).toBeVisible();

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
    await expect(
      page.getByText("member can watch every channel again")
    ).toBeVisible();
  }
});

test("the controls say they are not on until the list is saved", async ({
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
  const notYet = controls.getByText("Not on yet", { exact: false });
  const unsaved = controls.getByText("not saved yet", { exact: false });
  const save = controls.getByRole("button", { name: "Save allowed channels" });

  await expect(toggle).not.toBeChecked();
  await expect(notYet).toHaveCount(0);
  await toggle.click();
  await expect(notYet).toBeVisible();
  await controls.getByLabel("Kiln").check();
  await expect(notYet).toBeVisible();

  await save.click();
  await expect(page.getByText("member can watch 1 channel")).toBeVisible();
  await expect(notYet).toHaveCount(0);
  await expect(unsaved).toHaveCount(0);
  await expect(save).toBeDisabled();

  // A channel taken out counts only once it is saved, too.
  await controls.getByLabel("Kiln").uncheck();
  await expect(unsaved).toBeVisible();
  await expect(notYet).toHaveCount(0);
  await controls.getByLabel("Kiln").check();
  await expect(unsaved).toHaveCount(0);

  // Off counts at once; on again, the last choice is there, ready to save.
  await toggle.click();
  await expect(
    page.getByText("member can watch every channel again")
  ).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Edit member" }).click();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(notYet).toBeVisible();
  await expect(controls.getByLabel("Kiln")).toBeChecked();
  await expect(controls.getByText("1 chosen")).toBeVisible();
  await expect(save).toBeEnabled();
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
  await controls.getByRole("button", { name: "Save allowed channels" }).click();
  await expect(page.getByText("member can watch 1 channel")).toBeVisible();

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
    await member
      .getByRole("link", { name: "Open the channels you can watch" })
      .click();
    await member
      .getByRole("list", { name: "Channels you can watch" })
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
      member.getByText("No subscriptions to channels you can watch.")
    ).toBeVisible();
    await expect(
      member.getByText("Search for a channel above", { exact: false })
    ).toHaveCount(0);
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
  const save = controls.getByRole("button", { name: "Save allowed channels" });
  await expect(save).toBeDisabled();
  await controls.getByLabel("Kids Craft").uncheck();
  await expect(controls.getByText("0 chosen, not saved yet")).toBeVisible();
  await controls.getByLabel("Kids Craft").check();
  await expect(save).toBeDisabled();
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
