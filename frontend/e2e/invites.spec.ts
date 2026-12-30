import { anonymousContext, contextAs, expect, test } from "./fixtures";

test("an invite link lets a new member join and greets them", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Make an invite link" }).click();
  await page.getByLabel("Who is it for? (optional)").fill("Mum");
  await page.getByRole("button", { name: "Make link" }).click();
  const link = await page
    .getByLabel("Invite link", { exact: true })
    .inputValue();
  expect(link).toMatch(/\/join\?token=/);
  const pending = page.locator('[data-setting="invites"]');
  // These tests open Horde at 127.0.0.1, where nobody else can follow the link.
  await expect(pending).toContainText("This link only works on this computer");
  await expect(pending.getByText("Mum", { exact: true })).toBeVisible();

  const ctx = await anonymousContext(browser, baseURL);
  const guest = await ctx.newPage();
  await guest.goto(new URL(link).pathname + new URL(link).search);
  await expect(
    guest.getByRole("heading", { name: "Join Horde" })
  ).toBeVisible();
  await expect(guest.getByText("For Mum")).toBeVisible();
  await guest.getByLabel("Username").fill("mum");
  await guest.getByLabel("Password", { exact: true }).fill("mum-password");
  await guest.getByLabel("Repeat password").fill("mum-password");
  await guest.getByRole("button", { name: "Create account" }).click();

  // Signed in on Home, with a welcome that stays closed once dismissed.
  const welcome = guest.getByRole("region", { name: "Welcome, mum" });
  await expect(welcome).toBeVisible();
  await expect(
    welcome.getByRole("link", { name: "Subscribe to channels" })
  ).toBeVisible();
  expect(new URL(guest.url()).pathname).toBe("/");
  await welcome.getByRole("button", { name: "Got it" }).click();
  await expect(welcome).toHaveCount(0);
  await guest.reload();
  await expect(
    guest.getByRole("link", { name: "Home", exact: true })
  ).toBeVisible();
  await expect(welcome).toHaveCount(0);

  // The link worked once.
  const again = await ctx.browser()!.newContext({
    baseURL,
    storageState: { cookies: [], origins: [] },
  });
  const second = await again.newPage();
  await second.goto(new URL(link).pathname + new URL(link).search);
  await expect(
    second.getByRole("heading", { name: "This invite doesn’t work" })
  ).toBeVisible();
  await again.close();
  await ctx.close();

  // Used invites leave the pending list.
  await page.reload();
  await expect(pending.getByText("Mum", { exact: true })).toHaveCount(0);
});

test("a revoked invite link stops working", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Make an invite link" }).click();
  await page.getByRole("button", { name: "Make link" }).click();
  const link = await page
    .getByLabel("Invite link", { exact: true })
    .inputValue();
  const pending = page.locator('[data-setting="invites"]');
  await pending.getByRole("button", { name: "Revoke" }).click();
  await expect(pending.getByText("Unnamed invite")).toHaveCount(0);

  const ctx = await anonymousContext(browser, baseURL);
  const guest = await ctx.newPage();
  await guest.goto(new URL(link).pathname + new URL(link).search);
  await expect(
    guest.getByRole("heading", { name: "This invite doesn’t work" })
  ).toBeVisible();
  await ctx.close();
});

test("the welcome tells an account only what it can do, and where Ask is", async ({
  browser,
  baseURL,
}) => {
  const ctx = await contextAs(browser, baseURL, "viewer");
  const tab = await ctx.newPage();
  await tab.goto("/");
  const welcome = tab.getByRole("region", { name: "Welcome, viewer" });
  // Nothing this account may not do, such as subscribing.
  await expect(welcome.getByRole("link")).toHaveText(["how"]);
  const about = welcome.getByRole("listitem").filter({ hasText: "Ask" });
  await expect(about).toHaveText(
    "Ask, the speech bubble at the top of every page, answers questions."
  );
  await expect(
    tab.locator("[data-horde='nav']").getByRole("button", { name: "Ask" })
  ).toBeVisible();

  // The installed app on a phone.
  const phone = await ctx.newPage();
  await phone.setViewportSize({ width: 390, height: 844 });
  await phone.addInitScript(() =>
    Object.defineProperty(Navigator.prototype, "standalone", {
      get: () => true,
    })
  );
  await phone.goto("/");
  await expect(
    phone.getByText("Ask, in the bar at the bottom, answers questions.")
  ).toBeVisible();
  await expect(
    phone.locator("[data-horde='tab-bar']").getByRole("button", { name: "Ask" })
  ).toBeVisible();

  // Without the permission there is no Ask to speak of.
  await tab.route(/\/api\/auth\/state$/, async (route) => {
    const response = await route.fetch();
    const state = (await response.json()) as { user: object };
    await route.fulfill({
      response,
      json: { ...state, user: { ...state.user, permissions: [] } },
    });
  });
  await tab.reload();
  await expect(welcome).toBeVisible();
  await expect(about).toHaveCount(0);
  await ctx.close();
});
