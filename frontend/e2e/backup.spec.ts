import type { APIRequestContext, Page } from "@playwright/test";
import { CSRF_HEADERS, expect, settled, test, videoCard } from "./fixtures";

/** Leave the library as a restore would: two videos not on disk and the prompt. */
async function seedRestore(request: APIRequestContext) {
  const resp = await request.post("/api/e2e/restored", {
    headers: CSRF_HEADERS,
  });
  expect(resp.ok()).toBeTruthy();
}

/** Answer the Restore finished prompt, so it doesn't cover the page. */
async function answerPrompt(request: APIRequestContext) {
  const resp = await request.post("/api/backup/restore/dismiss", {
    headers: CSRF_HEADERS,
  });
  expect(resp.ok()).toBeTruthy();
}

async function openCreateBackup(page: Page) {
  await page.goto("/settings?tab=system&find=backup");
  await page.getByRole("button", { name: "Create backup…" }).click();
  return page.getByRole("dialog", { name: "Create a backup" });
}

test("creating a backup downloads a zip", async ({ page }) => {
  const dialog = await openCreateBackup(page);
  const none = dialog.getByRole("radio", { name: /^No videos/ });
  // The seeded library has files with no link.
  await expect(none).toHaveAccessibleName(
    /Leaves out \d+ videos that can't be downloaded again/
  );
  await none.check();
  const download = page.waitForEvent("download");
  await dialog.getByRole("button", { name: "Download" }).click();

  expect((await download).suggestedFilename()).toMatch(
    /^horde-backup-\d{8}-\d{6}\.zip$/
  );
});

test("automatic backups say which videos they leave out", async ({ page }) => {
  await page.goto("/settings?tab=system&find=backup");
  const hint = page.getByText("Leaves out videos that can't be downloaded");
  await expect(hint).toBeVisible();

  await page.getByRole("button", { name: "Videos in each backup" }).click();
  await page.getByRole("option", { name: "All videos" }).click();
  await expect(hint).toHaveCount(0);
});

test("the all-videos option warns about size", async ({ page }) => {
  const dialog = await openCreateBackup(page);
  await expect(dialog.getByText(/Most backups don't need this/)).toHaveCount(0);

  await dialog.getByRole("radio", { name: /^All videos/ }).check();

  await expect(dialog.getByText(/Most backups don't need this/)).toBeVisible();
});

test("the passphrase must be typed twice", async ({ page }) => {
  const dialog = await openCreateBackup(page);
  const download = dialog.getByRole("button", { name: "Download" });
  await dialog
    .getByRole("checkbox", { name: "Protect with a passphrase" })
    .check();

  await dialog.getByLabel("Passphrase", { exact: true }).fill("orchard-lamp");
  await dialog.getByLabel("Passphrase again").fill("orchard-lam");
  await expect(download).toBeDisabled();
  await expect(dialog.getByText("The passphrases don't match.")).toBeVisible();

  await dialog.getByLabel("Passphrase again").fill("orchard-lamp");
  await expect(download).toBeEnabled();
});

test("restore finished offers to queue the downloads", async ({
  page,
  request,
}) => {
  await seedRestore(request);
  await page.goto("/");

  const dialog = page.getByRole("dialog", { name: "Restore finished" });
  await expect(dialog).toBeVisible();
  await expect(
    dialog.getByText("8 videos, 3 accounts and 2 playlists", { exact: false })
  ).toBeVisible();
  await expect(
    dialog.getByText("1 video can be downloaded again (about 50 MB). Queue it?")
  ).toBeVisible();

  await dialog.getByRole("button", { name: "Queue all" }).click();

  await expect(dialog).toBeHidden();
  await expect(page.getByText("Queued 1 video to download")).toBeVisible();
  // Answered: it doesn't come back.
  await settled(page);
  await page.reload();
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(
    page.getByRole("dialog", { name: "Restore finished" })
  ).toHaveCount(0);
});

test("not on disk videos are marked and filterable", async ({
  page,
  request,
}) => {
  await seedRestore(request);
  await answerPrompt(request);
  await page.goto("/?missing=1");

  for (const title of ["Restored talk", "Home movie"]) {
    await expect(videoCard(page, title)).toBeVisible();
    await expect(videoCard(page, title).getByText("Not on disk")).toBeVisible();
  }
  await expect(videoCard(page, "Aurora Drift")).toHaveCount(0);

  await page.getByRole("button", { name: "Clear filter: Not on disk" }).click();

  await expect(page).not.toHaveURL(/missing=1/);
  await expect(videoCard(page, "Aurora Drift").first()).toBeVisible();
  await expect(videoCard(page, "Home movie").first()).toBeVisible();
});

test("a missing import explains why it can't come back", async ({
  page,
  request,
}) => {
  await seedRestore(request);
  await answerPrompt(request);
  await page.goto("/?missing=1");

  await videoCard(page, "Home movie").click();

  await expect(page).toHaveURL(/\/watch\//);
  const panel = page.locator("[data-horde='missing-file']");
  await expect(panel).toContainText("This video's file isn't on this server.");
  await expect(panel).toContainText("can't be downloaded again");
  await expect(
    panel.getByRole("button", { name: "Download again" })
  ).toHaveCount(0);
  await expect(page.locator("video")).toHaveCount(0);
});

test("a missing video with a source can be downloaded again", async ({
  page,
  request,
}) => {
  await seedRestore(request);
  await answerPrompt(request);
  await page.goto("/?missing=1");

  await videoCard(page, "Restored talk").click();

  const panel = page.locator("[data-horde='missing-file']");
  await expect(panel).toContainText("This video's file isn't on this server.");
  await panel.getByRole("button", { name: "Download again" }).click();
  await expect(
    page.getByText("Downloading it again", { exact: false })
  ).toBeVisible();
});

test("automatic backups refuse a relative folder and can back up now", async ({
  page,
}) => {
  await page.goto("/settings?tab=system&find=backup");
  const folder = page.getByLabel("Folder", { exact: true });
  const saved = await folder.inputValue();

  await folder.fill("backups");
  await page.getByRole("button", { name: "Save", exact: true }).click();

  await expect(
    page.getByText("Use a full path to the folder, starting with /.")
  ).toBeVisible();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(folder).toHaveValue(saved);

  await page.getByRole("button", { name: "Back up now" }).click();

  await expect(page.getByText(/^Last backup/)).toBeVisible();
  await expect(
    page.getByText(/\/horde-backup-\d{8}-\d{6}\.zip$/)
  ).toBeVisible();
});

test("a backup with a passphrase is checked before it can be restored", async ({
  page,
  request,
}) => {
  const token = await request.post("/api/backup/download-token", {
    headers: CSRF_HEADERS,
    data: { media: "none", passphrase: "orchard-lamp" },
  });
  expect(token.ok()).toBeTruthy();
  const zip = await request.get(((await token.json()) as { url: string }).url);
  expect(zip.ok()).toBeTruthy();
  await page.goto("/settings?tab=system&find=restore");

  await page.getByLabel("Backup file (.zip)").setInputFiles({
    name: "locked.zip",
    mimeType: "application/zip",
    buffer: await zip.body(),
  });
  // Read from the file itself, before anything is uploaded.
  const passphrase = page.getByLabel("This backup is protected. Passphrase");
  await passphrase.fill("orchard-lamb");
  await page.getByRole("button", { name: "Upload and check" }).click();

  await expect(
    page.getByRole("alert").filter({ hasText: "Wrong passphrase" })
  ).toBeVisible();

  await passphrase.fill("orchard-lamp");
  await page.getByRole("button", { name: "Upload and check" }).click();

  await expect(page.getByText("Protected with a passphrase")).toBeVisible();
  // Not started here: starting a restore restarts the server.
  const restore = page.getByRole("button", { name: "Restore", exact: true });
  await expect(restore).toBeDisabled();
  await page.getByLabel(/to confirm/).fill("RESTORE");
  await expect(restore).toBeEnabled();
  await page.getByRole("button", { name: "Choose another backup" }).click();
  await expect(page.getByLabel("Backup file (.zip)")).toBeVisible();
});
