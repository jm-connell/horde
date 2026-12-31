import fs from "node:fs";
import path from "node:path";
import type { Page } from "@playwright/test";
import {
  contextAs,
  expect,
  feedCard,
  openNav,
  test,
  videoCard,
} from "./fixtures";
import { appDownloads as downloads } from "./runtime";

// A copy of a seeded video laid out the way yt-dlp and Horde name files.
const archiveDir = path.join(downloads, "Harbor Archive");
const archived = path.join(archiveDir, "2023", "Night Pier [abcdefghijk].mp4");
// Tube Archivist's layout: <channel id>/<video id>.mp4, nothing else to go on.
const tubeArchivistDir = path.join(downloads, "UCBa659QWEk1AI4Tg--mrJ2A");

function dropArchivedFile() {
  fs.mkdirSync(path.dirname(archived), { recursive: true });
  fs.copyFileSync(
    path.join(downloads, "Northwind/2024/Paper Kites.mp4"),
    archived
  );
}

test.afterEach(() => {
  fs.rmSync(archiveDir, { recursive: true, force: true });
  fs.rmSync(tubeArchivistDir, { recursive: true, force: true });
});

test("import queue approves a dropped file into the library", async ({
  page,
}) => {
  await page.goto("/import");
  await expect(
    page.getByText("Drop .mp4, .mkv, .webm, .m4v or .mov files here")
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Choose files" })
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Scan for new files" })
  ).toBeVisible();
  await expect(page.locator("input[value='Unreviewed drop']")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Save & approve" })
  ).toBeDisabled();
  await expect(page.getByRole("button", { name: "Skip" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete" })).toBeVisible();

  const channel = page.getByRole("combobox");
  await channel.fill("North");
  await expect(page.getByText("Tab · Northwind")).toBeVisible();
  await channel.press("Tab");
  await expect(channel).toHaveValue("Northwind");
  await page.getByRole("button", { name: "Save & approve" }).click();

  await expect(page.getByText("Nothing to import.")).toBeVisible();
  await expect(page.getByRole("link", { name: /^Import\b/ })).not.toContainText(
    "1"
  );

  await openNav(page, "Home");
  await expect(videoCard(page, "Unreviewed drop")).toBeVisible();
  await page.getByRole("button", { name: /Northwind/ }).click();
  await expect(feedCard(page, "Unreviewed drop")).toBeVisible();
});

test("a file from an existing archive is filled in and approved in bulk", async ({
  page,
}) => {
  dropArchivedFile();
  await page.goto("/import");
  await page.getByRole("button", { name: "Scan for new files" }).click();
  await expect(
    page.getByText("Added 1 file to the import queue")
  ).toBeVisible();

  await expect(page.locator("input[value='Night Pier']")).toBeVisible();
  await expect(
    page.getByText("Filled in from folder and file name.")
  ).toBeVisible();
  await expect(
    page.getByRole("status").filter({ hasText: "1 of 2 files" })
  ).toBeVisible();

  await page.getByRole("button", { name: "Approve 1 ready" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Approve" })
    .click();
  await expect(page.getByText("Approved 1 video")).toBeVisible();
  // The file without a channel waits; the archived one is in the library.
  await expect(page.locator("input[value='Unreviewed drop']")).toBeVisible();
  await expect(page.locator("input[value='Night Pier']")).toHaveCount(0);
  expect(fs.existsSync(archived)).toBe(true);

  await openNav(page, "Home");
  await expect(videoCard(page, "Night Pier")).toBeVisible();
});

test("Fetch details from YouTube fills the form from the file's id", async ({
  page,
}) => {
  dropArchivedFile();
  await page.goto("/import");
  await page.getByRole("button", { name: "Scan for new files" }).click();
  await expect(page.locator("input[value='Night Pier']")).toBeVisible();
  // Only the archived file has a YouTube id in its name.
  await expect(
    page.getByRole("button", { name: "Fetch details from YouTube" })
  ).toHaveCount(1);

  await page
    .getByRole("button", { name: "Fetch details from YouTube" })
    .click();
  await expect(
    page.locator("input[value='E2E looked-up title']")
  ).toBeVisible();
  await expect(page.getByText("Filled in from YouTube.")).toBeVisible();
});

test("files known only by their YouTube id are fetched and approved in bulk", async ({
  page,
}) => {
  fs.mkdirSync(tubeArchivistDir, { recursive: true });
  for (const id of ["2tdiKTSdE9Y", "bcdefghijkl"]) {
    fs.copyFileSync(
      path.join(downloads, "Northwind/2024/Paper Kites.mp4"),
      path.join(tubeArchivistDir, `${id}.mp4`)
    );
  }
  await page.goto("/import");
  await page.getByRole("button", { name: "Scan for new files" }).click();
  await expect(
    page.getByText("Added 2 files to the import queue")
  ).toBeVisible();
  await expect(
    page
      .getByRole("status")
      .filter({ hasText: "2 files have a YouTube id but no channel" })
  ).toBeVisible();

  await page.getByRole("button", { name: "Fetch 2 from YouTube" }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: "Fetch and approve" })
    .click();
  await expect(page.getByText("Approved 2 videos")).toBeVisible();
  // The seeded drop has no YouTube id and waits; the files stay on disk.
  await expect(page.locator('[data-horde="import-item"]')).toHaveCount(1);
  await expect(page.locator("input[value='Unreviewed drop']")).toBeVisible();
  expect(fs.existsSync(path.join(tubeArchivistDir, "2tdiKTSdE9Y.mp4"))).toBe(
    true
  );

  await openNav(page, "Home");
  await expect(videoCard(page, "E2E looked-up title").first()).toBeVisible();
});

test("approving one file keeps what was typed into another", async ({
  page,
}) => {
  dropArchivedFile();
  await page.goto("/import");
  await page.getByRole("button", { name: "Scan for new files" }).click();
  const item = (title: string) =>
    page
      .locator('[data-horde="import-item"]')
      .filter({ has: page.locator(`input[value='${title}']`) });
  const archived = item("Night Pier");
  // The suggested channel is corrected by hand.
  await expect(archived.getByRole("combobox")).toHaveValue("Harbor Archive");
  await archived.getByRole("combobox").fill("Real Channel");

  // Approving the other (seeded) file reloads the list.
  const drop = item("Unreviewed drop");
  await drop.getByRole("combobox").fill("Northwind");
  await drop.getByRole("combobox").press("Tab");
  await drop.getByRole("button", { name: "Save & approve" }).click();
  await expect(item("Unreviewed drop")).toHaveCount(0);

  await expect(archived.getByRole("combobox")).toHaveValue("Real Channel");
});

const seededVideo = () =>
  fs.readFileSync(path.join(downloads, "Northwind/2024/Paper Kites.mp4"));

/** The file chooser behind "Choose files". */
const chooser = (page: Page) => page.locator('main input[type="file"]').first();
const uploadRow = (page: Page, name: string) =>
  page.locator('[data-horde="import-upload"]').filter({ hasText: name });

test("an upload the proxy refuses says why until it is dismissed", async ({
  page,
}) => {
  await page.clock.install();
  // What nginx answers above its client_max_body_size: a page of its own.
  await page.route("**/api/review/upload", (route) =>
    route.fulfill({
      status: 413,
      contentType: "text/html",
      body: "<html><h1>413 Request Entity Too Large</h1></html>",
    })
  );
  await page.goto("/import");
  await chooser(page).setInputFiles({
    name: "holiday.mp4",
    mimeType: "video/mp4",
    buffer: Buffer.from("more than nginx lets through"),
  });

  const row = uploadRow(page, "holiday.mp4");
  const reason = row.getByText(
    "The web server in front of Horde refused this file as too large."
  );
  await expect(reason).toBeVisible();
  await expect(row.getByRole("link")).toHaveAttribute(
    "href",
    "/wiki/ops/troubleshooting/#proxy-too-large"
  );
  await page.clock.fastForward("05:00");
  await expect(reason).toBeVisible();

  await row.getByRole("button", { name: /^Dismiss/ }).click();
  await expect(row).toHaveCount(0);
});

test("files that can't be imported are named when others are uploaded", async ({
  page,
}) => {
  await page.route("**/api/review/upload", (route) =>
    route.fulfill({ status: 500, body: "" })
  );
  await page.goto("/import");
  const file = (name: string) => ({
    name,
    mimeType: "application/octet-stream",
    buffer: Buffer.from(name),
  });
  await chooser(page).setInputFiles(
    ["old tape.avi", "photo.jpg", "party.mkv"].map(file)
  );

  await expect(uploadRow(page, "party.mkv")).toBeVisible();
  const left = uploadRow(page, "2 files");
  await expect(left).toContainText("Not uploaded");
  await expect(left).toContainText("old tape.avi, photo.jpg");
  await left.getByRole("button", { name: /^Dismiss/ }).click();
  await expect(left).toHaveCount(0);
});

test("an upload goes on after leaving Import, and shows on coming back", async ({
  page,
}) => {
  let finish = () => {};
  const held = new Promise<void>((resolve) => (finish = resolve));
  await page.route("**/api/review/upload", async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/import");
  await chooser(page).setInputFiles({
    name: "Harbor walk.mp4",
    mimeType: "video/mp4",
    buffer: seededVideo(),
  });
  const row = uploadRow(page, "Harbor walk.mp4");
  await expect(row).toContainText("%");

  await openNav(page, "Home");
  await expect(videoCard(page, "Paper Kites").first()).toBeVisible();
  await openNav(page, "Import");
  await expect(row).toContainText("%");

  // Closing the tab would end it: the browser asks first.
  const asked = page.waitForEvent("dialog");
  await page.close({ runBeforeUnload: true });
  const dialog = await asked;
  expect(dialog.type()).toBe("beforeunload");
  await dialog.dismiss();

  finish();
  await expect(page.locator("input[value='Harbor walk']")).toBeVisible();
  await expect(row).toHaveCount(0);
});

test("a file that is there already is named on the second one", async ({
  page,
}) => {
  await page.goto("/import");
  const upload = (name: string) =>
    chooser(page).setInputFiles({
      name,
      mimeType: "video/mp4",
      buffer: seededVideo(),
    });
  const item = (title: string) =>
    page
      .locator('[data-horde="import-item"]')
      .filter({ has: page.locator(`input[value='${title}']`) });
  await upload("Harbor walk.mp4");
  await expect(item("Harbor walk")).toBeVisible();
  await expect(uploadRow(page, "Harbor walk.mp4")).toHaveCount(0);
  await upload("Same again.mp4");

  await expect(item("Same again")).toContainText(
    "You already have this: “Harbor walk” is waiting here already"
  );
  await expect(item("Harbor walk")).not.toContainText("You already have this");

  // Once the first is in the library, the notice leads to it.
  await item("Harbor walk").getByRole("combobox").fill("Northwind");
  await item("Harbor walk").getByRole("combobox").press("Tab");
  await item("Harbor walk")
    .getByRole("button", { name: "Save & approve" })
    .click();
  await expect(item("Harbor walk")).toHaveCount(0);
  await item("Same again").getByRole("link", { name: "Harbor walk" }).click();
  await expect(
    page.getByRole("heading", { name: "Harbor walk" })
  ).toBeVisible();
});

test("a picture that is still being made is said in words, not shown broken", async ({
  page,
}) => {
  // The list says there is a thumbnail, but its file is not there (yet).
  await page.route(/\/api\/review\?limit=(?!1&)/, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { items: object[] };
    const items = body.items.map((i) => ({ ...i, has_thumbnail: true }));
    await route.fulfill({ response, json: { ...body, items } });
  });
  await page.route(/\/api\/thumbnails\//, (route) =>
    route.fulfill({ status: 404, json: { detail: "No thumbnail" } })
  );
  let made = () => {};
  const making = new Promise<void>((done) => (made = done));
  await page.route(/\/thumbnail\/candidates/, async (route) => {
    if (route.request().method() === "GET")
      return route.fulfill({
        contentType: "image/svg+xml",
        body: '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="9"/>',
      });
    await making;
    const url = "/api/videos/1/thumbnail/candidates/0";
    await route.fulfill({
      json: { candidates: [{ index: 0, at_seconds: 1, url }] },
    });
  });

  await page.goto("/import");
  const item = page.locator("[data-horde='import-item']");
  await expect(item.getByText("Making a thumbnail…")).toBeVisible();
  await expect(item.locator("img")).toHaveCount(0);

  made();
  await expect(item.locator("img")).toBeVisible();
  await expect(item.getByText("Making a thumbnail…")).toHaveCount(0);
});

test("a member is told that Import holds other people's files too", async ({
  page,
  browser,
  baseURL,
}) => {
  const shared = "Everybody who may import sees the same files.";
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto("/import");
  await expect(member.locator("[data-horde='import-item']")).toBeVisible();
  await expect(member.getByText(shared)).toBeVisible();
  await ctx.close();

  await page.goto("/import");
  await expect(page.locator("[data-horde='import-item']")).toBeVisible();
  await expect(page.getByText(shared)).toHaveCount(0);
});
