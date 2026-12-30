import fs from "node:fs/promises";
import { chromium, type Page } from "@playwright/test";
import { storageStatePath } from "./accounts";
import { CSRF_HEADERS, expect, test as base, videoCard } from "./fixtures";
import { appPort } from "./runtime";

/**
 * The browser's own Back button. Chrome passes over a history entry that a
 * page made without the person touching it, and over the page's entries before
 * it, so one made at the wrong time makes Back leave Horde. Playwright's
 * `goBack` does not do that; an extension's `tabs.goBack` does.
 */
interface Tab {
  page: Page;
  /** Press Back. */
  back: () => Promise<void>;
  /** Whether `selector` is on the page. Asked without Playwright, whose reads
   *  count as the person touching the page. */
  shows: (selector: string) => Promise<boolean>;
  path: () => string;
}

const test = base.extend<{ tab: Tab }>({
  tab: async ({ request }, use, testInfo) => {
    const reset = await request.post("/api/e2e/reset", {
      headers: CSRF_HEADERS,
    });
    expect(reset.ok()).toBeTruthy();
    const extension = testInfo.outputPath("extension");
    await fs.mkdir(extension, { recursive: true });
    await fs.writeFile(
      `${extension}/manifest.json`,
      JSON.stringify({
        manifest_version: 3,
        name: "Back button",
        version: "1",
        background: { service_worker: "worker.js" },
      })
    );
    await fs.writeFile(`${extension}/worker.js`, "");
    const executablePath = process.env.PW_CHROMIUM_EXECUTABLE || undefined;
    const context = await chromium.launchPersistentContext(
      "", // a temporary profile
      {
        // The headless shell, which the other specs use, has no extensions.
        ...(executablePath ? { executablePath } : { channel: "chromium" }),
        baseURL: `http://127.0.0.1:${appPort}`,
        viewport: { width: 390, height: 844 },
        ignoreDefaultArgs: ["--disable-extensions"],
        args: [
          "--headless=new",
          `--disable-extensions-except=${extension}`,
          `--load-extension=${extension}`,
        ],
      }
    );
    const saved = await fs.readFile(storageStatePath("admin"), "utf8");
    await context.addCookies(JSON.parse(saved).cookies);
    const worker =
      context.serviceWorkers()[0] ??
      (await context.waitForEvent("serviceworker"));
    const page = context.pages()[0];
    const cdp = await context.newCDPSession(page);
    await use({
      page,
      back: () => worker.evaluate("chrome.tabs.goBack()"),
      shows: async (selector) => {
        const { result } = await cdp.send("Runtime.evaluate", {
          expression: `!!document.querySelector(${JSON.stringify(selector)})`,
          userGesture: false,
        });
        return result.value as boolean;
      },
      path: () => new URL(page.url()).pathname,
    });
    await context.close();
  },
});

const QUESTION = '[role="dialog"][aria-modal="true"]';
const ASK = '[data-horde="help-chat"]';
/** The selection bar: its "Add note" button. */
const SELECTING = 'button[aria-haspopup="dialog"]';

/** Playlists, then the library. */
async function openLibrary({ page }: Tab) {
  await page.goto("/playlists");
  await page.getByRole("link", { name: "HORDE" }).click();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
}

test("Back closes a question, then goes back a page", async ({ tab }) => {
  await openLibrary(tab);
  const { page } = tab;
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await videoCard(page, "Kiln fire").click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await tab.back();
  await expect.poll(() => tab.shows(QUESTION)).toBe(false);
  expect(tab.path()).toBe("/");
  // Select mode, which the question was asked from, is next.
  await tab.back();
  await expect.poll(() => tab.shows(SELECTING)).toBe(false);
  expect(tab.path()).toBe("/");
  await tab.back();
  await expect.poll(tab.path).toBe("/playlists");
});

test("Back from a question that is busy stays in Horde", async ({ tab }) => {
  await openLibrary(tab);
  const { page } = tab;
  let asked = false;
  await page.route("**/api/videos/**", (route) => {
    if (route.request().method() === "GET") return route.continue();
    asked = true; // and never answered
  });
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await videoCard(page, "Kiln fire").click();
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /trash|^Delete/ })
    .click();
  await expect.poll(() => asked).toBe(true);
  await tab.back();
  await page.waitForTimeout(500);
  expect(await tab.shows(QUESTION)).toBe(true);
  expect(tab.path()).toBe("/");
  // Select mode is under it, and has an entry of its own.
  await tab.back();
  await page.waitForTimeout(500);
  expect(await tab.shows(QUESTION)).toBe(true);
  await tab.back();
  await expect.poll(tab.path).toBe("/playlists");
});

test("Back after a reload with Ask open goes back one page", async ({
  tab,
}) => {
  await openLibrary(tab);
  const { page } = tab;
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(page.locator(ASK)).toBeVisible();
  await page.reload();
  // Ask is back by itself; nobody has touched the page.
  await expect.poll(() => tab.shows(ASK)).toBe(true);
  await page.waitForTimeout(500);
  await tab.back();
  await expect.poll(tab.path).toBe("/playlists");
});
