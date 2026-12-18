import { contextAs, expect, test } from "./fixtures";

test("the administrator reads, filters and follows the server log", async ({
  page,
}) => {
  await page.goto("/settings?tab=system");
  await page.getByRole("link", { name: "Open server log" }).click();
  await expect(page).toHaveURL(/\/logs$/);
  await expect(
    page.getByRole("heading", { name: "Server log", level: 1 })
  ).toBeVisible();
  const log = page.getByRole("list", { name: "Server log, newest first" });

  // Requests are logged with their timings.
  await expect(
    log.getByText(/^GET \/api\/.*\(first byte \d+ ms\)$/).first()
  ).toBeVisible();

  // A request made now shows up while following.
  const pinged = await page.request.get("/api/ping");
  const requestId = pinged.headers()["x-request-id"];
  const line = log.getByText(new RegExp(`^GET /api/ping 200, `)).first();
  await expect(line).toBeVisible({ timeout: 10_000 });

  // Following one request shows only its lines.
  await page
    .getByRole("button", { name: `Show only request ${requestId}` })
    .click();
  await expect(page.getByText(`Request ${requestId}`)).toBeVisible();
  await expect(log.getByRole("listitem")).toHaveCount(1);
  await page.getByRole("button", { name: "Show every request" }).click();

  // The text and level filters. Every start is marked (however far back the
  // server's start is by now).
  await page.getByLabel("Filter the log").fill("Horde is starting");
  await expect(log.getByRole("listitem").first()).toContainText(
    "Horde is starting"
  );
  await page.getByRole("button", { name: "Errors" }).click();
  await expect(page.getByRole("button", { name: "Errors" })).toHaveAttribute(
    "aria-pressed",
    "true"
  );
  await expect(page.getByText("No line matches.")).toBeVisible();
  await page.getByRole("button", { name: "Everything" }).click();
  await expect(log.getByRole("listitem").first()).toContainText(
    "Horde is starting"
  );
  await page.getByLabel("Filter the log").fill("no line says this");
  await expect(page.getByText("No line matches.")).toBeVisible();

  // The whole log downloads as text.
  const download = await page.request.get("/api/system/logs/download");
  expect(download.status()).toBe(200);
  expect(await download.text()).toContain("Horde is starting");
});

test("the server log is for administrators only", async ({
  browser,
  baseURL,
}) => {
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto("/logs");
  await expect(
    member.getByRole("heading", { name: "Not available for your account" })
  ).toBeVisible();
  await expect(
    member.getByText("Only an administrator can open this.")
  ).toBeVisible();
  expect((await ctx.request.get("/api/system/logs")).status()).toBe(403);
  expect((await ctx.request.get("/api/system/logs/download")).status()).toBe(
    403
  );
  await member.goto("/settings?tab=system");
  await expect(
    member.getByRole("link", { name: "Open server log" })
  ).toHaveCount(0);
  await ctx.close();
});
