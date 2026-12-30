import type { Page } from "@playwright/test";
import { ACCOUNTS } from "./accounts";
import {
  anonymousContext,
  CSRF_HEADERS,
  expect,
  signInWithForm,
  test,
  videoCard,
} from "./fixtures";

// A 2x2 PNG: small, but a real image the server has to decode.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEklEQVR4nGM8oaHBwMDAxAAGAA3qARx2dNdFAAAAAElFTkSuQmCC",
  "base64"
);

const background = (page: Page) => page.locator('[data-horde="background"]');

/** What the browser keeps for the sign-in page (and whether the settings cache is there). */
function storedLook(page: Page) {
  return page.evaluate(() => ({
    look: JSON.parse(localStorage.getItem("horde.login-look") ?? "null") as {
      theme?: string;
      backgroundEffect?: string;
    } | null,
    settingsCached: localStorage.getItem("horde.settings") !== null,
  }));
}

async function signOut(page: Page, username: string) {
  await page.getByRole("button", { name: new RegExp(`^${username}$`) }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await expect(
    page.getByRole("heading", { name: "Sign in to Horde" })
  ).toBeVisible();
}

test("the sign-in page wears the look of the last account signed in here", async ({
  page,
  browser,
  baseURL,
}) => {
  // `page` resets the seeded data; the visitor is a separate, cookie-less context.
  void page;
  const ctx = await anonymousContext(browser, baseURL);
  const p = await ctx.newPage();
  await p.goto("/");
  // Nobody has signed in on this browser yet: the default look.
  await expect(
    p.getByRole("heading", { name: "Sign in to Horde" })
  ).toBeVisible();
  await expect(p.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  await expect(background(p)).toHaveCount(0);

  await signInWithForm(p, "member", ACCOUNTS.member.password);
  await expect(videoCard(p, "Aurora Drift").first()).toBeVisible();
  await p.goto("/settings?tab=appearance");
  await p.getByRole("button", { name: "Theme" }).click();
  await p.getByRole("option", { name: "OLED (true black)" }).click();
  await p.getByRole("button", { name: /^Background animation:/ }).click();
  await p.getByRole("option", { name: "Rain" }).click();
  await expect
    .poll(async () => (await storedLook(p)).look)
    .toMatchObject({ theme: "oled", backgroundEffect: "rain" });

  await signOut(p, "member");
  await expect(p.locator("html")).toHaveAttribute("data-theme", "oled");
  await expect(p.locator('canvas[data-horde="background"]')).toBeVisible();
  // It came from its own key: the preferences cache stays empty while signed out.
  expect((await storedLook(p)).settingsCached).toBe(false);

  // Another account signs in on the same browser: its look replaces it.
  await signInWithForm(p, "viewer", ACCOUNTS.viewer.password);
  await expect(videoCard(p, "Aurora Drift").first()).toBeVisible();
  await expect(p.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  await expect
    .poll(async () => (await storedLook(p)).look)
    .toMatchObject({ theme: "default", backgroundEffect: "none" });
  await signOut(p, "viewer");
  await expect(p.locator("html")).not.toHaveAttribute("data-theme", /.+/);
  await expect(background(p)).toHaveCount(0);
  await ctx.close();
});

test("the sign-in page keeps the last account's text and interface size", async ({
  page,
  browser,
  baseURL,
}) => {
  void page;
  const ctx = await anonymousContext(browser, baseURL);
  const p = await ctx.newPage();
  /** The page's own font size, and the scale of the text on top of it. */
  const sizes = () =>
    p.evaluate(() => {
      const root = getComputedStyle(document.documentElement);
      return [root.fontSize, root.getPropertyValue("--ui-text-scale").trim()];
    });
  await p.goto("/login");
  const heading = p.getByRole("heading", { name: "Sign in to Horde" });
  await expect(heading).toBeVisible();
  const usual = await sizes();
  await signInWithForm(p, "member", ACCOUNTS.member.password);
  await expect(videoCard(p, "Aurora Drift").first()).toBeVisible();
  const saved = await ctx.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ui: { font_size: "small", text_size: "large" } },
  });
  expect(saved.ok()).toBeTruthy();
  await p.reload();
  await expect.poll(sizes).not.toEqual(usual);
  const chosen = await sizes();

  await signOut(p, "member");
  await expect.poll(sizes).toEqual(chosen);
  // And on the next visit.
  await p.goto("/login");
  await expect(heading).toBeVisible();
  await expect.poll(sizes).toEqual(chosen);
  expect((await storedLook(p)).settingsCached).toBe(false);

  // Whoever signs in next has their own.
  await signInWithForm(p, "viewer", ACCOUNTS.viewer.password);
  await expect(videoCard(p, "Aurora Drift").first()).toBeVisible();
  await expect.poll(sizes).toEqual(usual);
  await signOut(p, "viewer");
  await expect.poll(sizes).toEqual(usual);
  await ctx.close();
});

test("the sign-in page shows the last account's own background image without a session", async ({
  page,
  browser,
  baseURL,
}) => {
  void page;
  const ctx = await anonymousContext(browser, baseURL);
  const p = await ctx.newPage();
  await p.goto("/");
  await signInWithForm(p, "admin", ACCOUNTS.admin.password);
  await expect(videoCard(p, "Aurora Drift").first()).toBeVisible();

  const upload = await ctx.request.post("/api/backgrounds", {
    headers: CSRF_HEADERS,
    multipart: {
      file: { name: "bg.png", mimeType: "image/png", buffer: PNG },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const { id } = (await upload.json()) as { id: string };
  const saved = await ctx.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: {
      ui: {
        background_effect: "custom-image",
        custom_background_id: id,
        custom_background_mime: "image/png",
      },
    },
  });
  expect(saved.ok()).toBeTruthy();
  await p.reload();
  await expect(background(p).locator("img")).toHaveAttribute(
    "src",
    `/api/backgrounds/${id}`
  );
  // The copy for the sign-in page is in IndexedDB once it has been fetched.
  await expect
    .poll(() =>
      p.evaluate(
        () =>
          new Promise<string | null>((resolve) => {
            const req = indexedDB.open("horde-login-look", 1);
            req.onsuccess = () => {
              const db = req.result;
              const get = db
                .transaction("image", "readonly")
                .objectStore("image")
                .get("current");
              get.onsuccess = () => {
                db.close();
                resolve(
                  (get.result as { id?: string } | undefined)?.id ?? null
                );
              };
              get.onerror = () => resolve(null);
            };
            req.onerror = () => resolve(null);
          })
      )
    )
    .toBe(id);

  const backgroundRequests: string[] = [];
  p.on("request", (req) => {
    if (req.url().includes("/api/backgrounds/")) {
      backgroundRequests.push(req.url());
    }
  });
  await signOut(p, "admin");
  const img = background(p).locator("img");
  await expect(img).toHaveAttribute("src", /^blob:/);
  await expect
    .poll(() => img.evaluate((el: HTMLImageElement) => el.naturalWidth))
    .toBe(2);
  // Signed out, the server would refuse it: the page never asks.
  expect(backgroundRequests).toEqual([]);
  await ctx.close();
});
