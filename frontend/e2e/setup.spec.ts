import type { Page } from "@playwright/test";
import { expect, test } from "./fixtures";

/**
 * The wizard ignores clicks while it animates between steps and keeps both
 * steps' headings in the DOM until the transition ends; wait for that so a
 * click is never silently dropped.
 */
async function stepSettled(page: Page) {
  const headings = page.locator("main h1");
  await expect(async () => {
    await expect(headings).toHaveCount(1);
    // One heading may also mean that the slide is about to begin.
    await page.evaluate(
      () =>
        new Promise((done) =>
          requestAnimationFrame(() => requestAnimationFrame(done))
        )
    );
    expect(await headings.count()).toBe(1);
  }).toPass();
}

test("setup wizard walks each step and lands on Home", async ({ page }) => {
  await page.goto("/");
  // Nobody can sign in yet: the first step creates the administrator.
  await expect(
    page.getByRole("heading", { name: "Create the admin account" })
  ).toBeVisible();
  await page.getByLabel("Username").fill("owner");
  await page.getByLabel("Password", { exact: true }).fill("first-password");
  // Advice only: any non-empty password is accepted.
  await expect(page.getByTestId("password-strength")).toBeVisible();
  // Sharing offline downloads is an account setting for later, not a setup step.
  await expect(page.getByRole("checkbox")).toHaveCount(0);
  await page.getByLabel("Repeat password").fill("different-password");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.locator("form").getByRole("alert")).toContainText(
    "don’t match"
  );
  await page.getByLabel("Repeat password").fill("first-password");
  await page.getByRole("button", { name: "Create account" }).click();

  await expect(page).toHaveURL(/\/setup$/);
  await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
  await expect(page.getByText("Everyone signs in with their")).toBeVisible();
  // The bar counts the account just made, as the words do.
  await expect(page.getByText("Step 2 of 8")).toBeVisible();
  const bar = page
    .getByText("Horde setup")
    .locator("xpath=following-sibling::div[1]/span");
  await expect(bar).toHaveCount(8);
  await expect(bar.and(page.locator(".bg-accent"))).toHaveCount(2);

  // The account step is one-shot: it cannot be used to add a second admin.
  const again = await page.request.post("/api/auth/bootstrap", {
    headers: { "X-Horde-Request": "1" },
    data: { username: "intruder", password: "intruder-password" },
  });
  expect(again.status()).toBe(409);
  await expect(
    page.getByRole("link", { name: "Home", exact: true })
  ).toHaveCount(0);

  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Downloads" })).toBeVisible();
  await expect(page.getByText("Normalize volume on download")).toBeVisible();
  const quality = page.getByRole("button", { name: "Default quality" });
  await expect(quality).toContainText("Best available");
  await quality.click();
  await page.getByRole("option", { name: "1080p" }).click();
  await expect(quality).toContainText("1080p");

  await stepSettled(page);
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Downloads" })).toBeVisible();

  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { name: "Your devices" })
  ).toBeVisible();
  const picker = page.getByRole("radiogroup", {
    name: "Playback compatibility",
  });
  const av1 = picker.getByRole("radio", { name: /AV1 only/ });
  await expect(av1).toHaveAttribute("aria-checked", "true");
  const sidecar = picker.getByRole("radio", { name: /AV1 \+ H\.264 copy/ });
  // Saying what people watch on picks the mode: computers alone keep AV1,
  // an iPhone in the house adds the H.264 copy.
  await page.getByLabel("Computers and Android phones").check();
  await expect(av1).toHaveAttribute("aria-checked", "true");
  await page.getByLabel("iPhones, iPads or Macs").check();
  await expect(sidecar).toHaveAttribute("aria-checked", "true");
  // The formats are said in words, for somebody who never heard of them.
  await expect(
    page.getByRole("status").filter({
      hasText: "cannot play AV1, YouTube’s newest video format",
    })
  ).toBeVisible();

  await stepSettled(page);
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("heading", { name: "Downloads" })).toBeVisible();
  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { name: "Your devices" })
  ).toBeVisible();
  await expect(sidecar).toHaveAttribute("aria-checked", "true");

  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("heading", { name: "Look" })).toBeVisible();
  // A reload stays on the same step.
  await page.reload();
  await expect(page.getByRole("heading", { name: "Look" })).toBeVisible();
  // The browser's Back goes one step back, as the wizard's own does, and
  // does not leave Horde.
  await page.goBack();
  await expect(
    page.getByRole("heading", { name: "Playback compatibility" })
  ).toBeVisible();
  await stepSettled(page);
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByRole("heading", { name: "Downloads" })).toBeVisible();
  await stepSettled(page);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Welcome" })).toBeVisible();
  for (const next of ["Downloads", "Playback compatibility", "Look"]) {
    await stepSettled(page);
    await page.getByRole("button", { name: "Continue" }).click();
    await expect(page.getByRole("heading", { name: next })).toBeVisible();
  }
  const oled = page.getByRole("button", { name: "OLED (true black)" });
  await oled.click();
  await expect(oled).toHaveAttribute("aria-pressed", "true");

  await stepSettled(page);
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { name: "AI (optional)" })
  ).toBeVisible();
  // One name for leaving it out: "Skip" beside "Skip for now" read as two.
  await expect(
    page.getByRole("button", { name: "Skip for now" })
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Continue" })).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Skip", exact: true })
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Connect a provider" }).click();
  await expect(page.getByText("Horde runs in Docker, so")).toBeVisible();
  // On a desktop the same hint points at localhost instead.
  await page.route("**/api/health", async (route) => {
    const res = await route.fetch();
    const body = await res.json();
    await route.fulfill({
      response: res,
      json: { ...body, runtime: "desktop" },
    });
  });
  await page.reload();
  await page.getByRole("button", { name: "Connect a provider" }).click();
  await expect(page.getByText("A local Ollama is at")).toContainText(
    "http://localhost:11434"
  );
  await expect(page.getByText("Horde runs in Docker, so")).toHaveCount(0);
  // The bundled Ollama is a Compose service, so a desktop does not offer it.
  await expect(
    page.getByRole("button", { name: "Run Ollama for me" })
  ).toHaveCount(0);
  await page.unroute("**/api/health");
  await page.reload();
  await page.getByRole("button", { name: "Connect a provider" }).click();
  await page.getByLabel("API key or server URL").fill("AIza-e2e-placeholder");
  await expect(page.getByText("Google Gemini key")).toBeVisible();
  await page.getByRole("button", { name: "Run Ollama for me" }).click();
  await expect(
    page.getByText("docker compose --profile ai up -d")
  ).toBeVisible();
  // The choice, and the button that goes on without having connected.
  await page.getByRole("button", { name: "Skip for now" }).last().click();

  // YouTube history is optional and lands on the new administrator's account.
  await expect(
    page.getByRole("heading", { name: "YouTube history (optional)" })
  ).toBeVisible();
  await page.getByLabel("Choose export").setInputFiles({
    name: "watch-history.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify([
        {
          header: "YouTube",
          title: "Watched First video",
          titleUrl: "https://www.youtube.com/watch?v=wizard00001",
          time: "2024-05-01T10:00:00.000Z",
        },
      ])
    ),
  });
  await page.getByRole("button", { name: "Import", exact: true }).click();
  await expect(page.getByText("1 new view")).toBeVisible();
  await page.getByRole("button", { name: "Done" }).click();

  await expect(page.getByRole("heading", { name: /You.re set/ })).toBeVisible();
  // The UI syncs settings to the server on a short debounce, so wait for the
  // server state instead of reading it once.
  await expect
    .poll(
      async () =>
        JSON.stringify(await (await page.request.get("/api/settings")).json()),
      { message: "the chosen playback mode reaches the server" }
    )
    .toContain('"sidecar"');
  await expect
    .poll(
      async () =>
        JSON.stringify(await (await page.request.get("/api/settings")).json()),
      { message: "the chosen download quality reaches the server" }
    )
    .toContain('"default_download_preset":"1080p"');
  await page.getByRole("button", { name: "Get started" }).click();
  // An empty library opens on Home, which says what to do first.
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("heading", { name: "Get started" })
  ).toBeVisible();
  // Back from there does not go through the steps that are done.
  await expect
    .poll(() => page.evaluate(() => window.history.state?.idx))
    .toBe(0);
  await page.getByRole("link", { name: "Open Download" }).click();
  await expect(page).toHaveURL(/\/download$/);
  await expect(
    page.getByRole("heading", { name: "Download", level: 1 })
  ).toBeVisible();
  // The quality chosen in the wizard is preselected for new links.
  await expect(page.getByRole("button", { name: "Quality" })).toContainText(
    "1080p"
  );
  await expect(
    page.getByRole("link", { name: "Home", exact: true })
  ).toBeVisible();

  // The empty library says what to do first.
  await page.getByRole("link", { name: "Home", exact: true }).click();
  const start = page.getByRole("region", { name: "Get started" });
  await expect(start).toBeVisible();
  for (const step of [
    "Download a video",
    "Subscribe to a channel",
    "Bring in videos you already have",
    "Add your household",
    "Turn on AI (optional)",
  ]) {
    await expect(start.getByText(step)).toBeVisible();
  }
  await start.getByRole("link", { name: "Open Subscriptions" }).click();
  await expect(page).toHaveURL(/\/subscriptions$/);
});

test("the first step can restore a backup instead", async ({ page }) => {
  await page.goto("/");
  await page
    .getByRole("button", {
      name: "Moving from another Horde? Restore from a backup",
    })
    .click();

  await expect(
    page.getByRole("heading", { name: "Restore from a backup" })
  ).toBeVisible();
  // Nobody is signed in: the server still checks what is uploaded.
  await page.getByLabel("Backup file (.zip)").setInputFiles({
    name: "not-a-backup.zip",
    mimeType: "application/zip",
    buffer: Buffer.from("not a zip"),
  });
  await page.getByRole("button", { name: "Upload and check" }).click();
  await expect(page.locator("main").getByRole("alert")).toBeVisible();

  await page
    .getByRole("button", { name: "Create a new account instead" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Create the admin account" })
  ).toBeVisible();
});
