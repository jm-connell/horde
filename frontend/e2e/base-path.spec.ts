import { spawn, type ChildProcess } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
  test as base,
  expect,
  type BrowserContext,
  type Page,
} from "@playwright/test";
import { ACCOUNTS } from "./accounts";
import { CSRF_HEADERS, saveToDevice, videoCard } from "./fixtures";
import { startProxy, type PathProxy } from "./proxy";
import { appPort } from "./runtime";

/**
 * Horde at a path of a shared address (`HORDE_BASE_PATH=/horde`), behind a proxy
 * that has nothing else to serve: every request that leaves the path is noted,
 * and is a page, picture or video that another app would have been asked for.
 */

const BASE = "/horde";
const port = appPort + 1000;
const server = `http://127.0.0.1:${port}`;
const repoRoot = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../.."
);

const test = base.extend<
  { strip: boolean; front: PathProxy; signedIn: Page },
  { horde: ChildProcess }
>({
  horde: [
    // eslint-disable-next-line no-empty-pattern -- Playwright wants a pattern, and this needs no other fixture
    async ({}, use) => {
      const child = spawn(
        process.env.E2E_PYTHON || "python3",
        ["e2e/serve.py", "--mode", "app", "--port", String(port)],
        {
          cwd: repoRoot,
          env: { ...process.env, HORDE_BASE_PATH: `${BASE}/` },
          stdio: "ignore",
        }
      );
      await expect
        .poll(
          () =>
            fetch(`${server}/api/ping`).then(
              (r) => r.ok,
              () => false
            ),
          {
            timeout: 60_000,
          }
        )
        .toBe(true);
      await use(child);
      child.kill();
    },
    { scope: "worker" },
  ],
  strip: [false, { option: true }],
  front: async ({ horde, strip }, use) => {
    void horde;
    const reset = await fetch(`${server}/api/e2e/reset`, {
      method: "POST",
      headers: CSRF_HEADERS,
    });
    expect(reset.ok).toBe(true);
    const front = await startProxy({ target: server, base: BASE, strip });
    await use(front);
    await front.close();
    expect(front.strays, "requests outside the base path").toEqual([]);
  },
  // Not the shared sign-ins: this server has its own, for its own path.
  storageState: { cookies: [], origins: [] },
  signedIn: async ({ page, front }, use) => {
    await page.goto(`${front.origin}${BASE}/`);
    await signIn(page);
    await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
    await use(page);
  },
});

async function signIn(page: Page) {
  await page.getByLabel("Username").fill(ACCOUNTS.admin.username);
  await page
    .getByLabel("Password", { exact: true })
    .fill(ACCOUNTS.admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

/** Answers a Horde at the root would not give in the same steps. It too refuses
 *  what is asked before signing in or saved just after signing out, and has no
 *  picture for some of the seeded videos. */
const unexpected = (front: PathProxy) =>
  front.refused.filter(
    (r) =>
      !/^401 (GET \/horde\/api\/(settings|auth\/\w+)|PATCH .*\/progress)$/.test(
        r
      ) &&
      !/^404 GET \/horde\/api\/(videos\/\d+\/sprites\/meta|thumbnails\/\d+(\?size=sm)?)$/.test(
        r
      )
  );

const at = (page: Page) => {
  const { pathname, search } = new URL(page.url());
  return pathname + search;
};

/** Pictures of Horde's that did not load. Some of the seeded videos have none:
 *  the page drops those a moment later. */
const brokenPictures = (page: Page) =>
  page.evaluate(() =>
    [...document.images]
      .filter((img) => img.src && img.complete && img.naturalWidth === 0)
      .map((img) => img.src)
  );

for (const strip of [false, true]) {
  test.describe(
    strip ? "a proxy that takes it off" : "a proxy that passes it on",
    () => {
      test.use({ strip });

      test("signs in, opens every page, survives a reload and signs out", async ({
        page,
        front,
        context,
      }) => {
        // As people type it, without the slash; then a link from elsewhere.
        await page.goto(`${front.origin}${BASE}`);
        await expect(page.getByLabel("Username")).toBeVisible();
        await expect.poll(() => at(page)).toBe("/horde/login?next=%2F");
        await page.goto(`${front.origin}${BASE}/history?range=all`);
        await signIn(page);
        await expect(
          page.getByRole("heading", { name: "History", level: 1 })
        ).toBeVisible();
        expect(at(page)).toMatch(/^\/horde\/history/);

        const cookies = await context.cookies(`${front.origin}${BASE}/`);
        expect(cookies.map((c) => [c.name, c.path])).toContainEqual([
          "horde_session",
          BASE,
        ]);
        // Not for the other apps at this address.
        expect(await context.cookies(`${front.origin}/other`)).toEqual([]);

        for (const [link, heading, where] of [
          ["Playlists", "Playlists", "/horde/playlists"],
          ["Subscriptions", "Subscriptions", "/horde/subscriptions"],
          ["Download", "Download", "/horde/download"],
          ["Import", /Import/, "/horde/import"],
          ["Settings", "Settings", "/horde/settings"],
          ["Home", "Home", "/horde/"],
        ] as const) {
          await page
            .locator("header")
            .getByRole("link", { name: link })
            .first()
            .click();
          await expect(
            page.getByRole("heading", { name: heading, level: 1 }).first()
          ).toBeVisible();
          await expect.poll(() => new URL(page.url()).pathname).toBe(where);
          await expect.poll(() => brokenPictures(page)).toEqual([]);
        }

        await videoCard(page, "Cedar Notes").first().click();
        await expect(
          page.getByRole("heading", { name: "Cedar Notes", level: 1 })
        ).toBeVisible();
        expect(at(page)).toMatch(/^\/horde\/watch\/\d+$/);
        await page.reload();
        await expect(
          page.getByRole("heading", { name: "Cedar Notes", level: 1 })
        ).toBeVisible();
        await page.goBack();
        await expect.poll(() => at(page)).toBe("/horde/");

        await page.locator("[data-horde='account-menu']").click();
        await page.getByRole("menuitem", { name: "Sign out" }).click();
        await expect(page.getByLabel("Username")).toBeVisible();
        expect(at(page)).toMatch(/^\/horde\/login/);
        expect(
          (await context.cookies(`${front.origin}${BASE}/`)).map((c) => c.name)
        ).not.toContain("horde_session");
        expect(unexpected(front)).toEqual([]);
      });

      test("plays a video, with its picture, subtitles and seek previews", async ({
        signedIn: page,
        front,
      }) => {
        // A press on a card already asks for the video, before the click.
        const card = videoCard(page, "Aurora Drift").first();
        const box = (await card.boundingBox())!;
        await page.mouse.move(box.x + box.width / 2, box.y + 60);
        const asked = page.waitForRequest(/\/horde\/api\/videos\/\d+$/);
        await page.mouse.down();
        await asked;
        await page.mouse.up();
        const video = page.locator("video").first();
        await expect
          .poll(() =>
            video.evaluate((v: HTMLVideoElement) => {
              v.muted = true;
              void v.play();
              return v.currentTime;
            })
          )
          .toBeGreaterThan(0.3);
        expect(
          await video.evaluate(
            (v: HTMLVideoElement) => new URL(v.currentSrc).pathname
          )
        ).toMatch(/^\/horde\/api\/videos\/\d+\/stream$/);
        // In the mini player on another page, and back through it.
        await page
          .locator("header")
          .getByRole("link", { name: "Home" })
          .click();
        const mini = page.locator(".player-mini");
        await expect(mini).toBeVisible();
        await mini.hover();
        await mini.getByRole("button", { name: "Expand" }).click();
        await expect.poll(() => at(page)).toMatch(/^\/horde\/watch\/\d+/);
        expect(unexpected(front)).toEqual([]);
      });

      test("opens the wiki, whichever way it is linked", async ({
        signedIn: page,
        front,
      }) => {
        const link = page.getByRole("link", { name: "Docs" });
        await expect(link).toHaveAttribute("href", "/horde/wiki/");
        // The folder without its slash is a redirect of the server's own.
        const moved = await page.request.get(`${front.origin}${BASE}/wiki`, {
          maxRedirects: 0,
        });
        if (moved.status() !== 200)
          expect(moved.headers()["location"]).toBe("/horde/wiki/");
      });
    }
  );
}

test("uploads and server-made pictures come back from the base path", async ({
  signedIn: page,
  front,
}) => {
  await page.goto(`${front.origin}${BASE}/account`);
  // The smallest PNG there is.
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
    "base64"
  );
  const profile = page.getByRole("region", { name: "Profile" });
  await profile
    .getByLabel("Profile picture file")
    .setInputFiles({ name: "me.png", mimeType: "image/png", buffer: png });
  await expect(page.getByText("Profile picture updated")).toBeVisible();
  const picture = profile.locator("img[src^='/horde/api/auth/avatar/']");
  await expect
    .poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth))
    .toBe(256);

  // A deleted video's picture is an address the server made.
  await page.goto(`${front.origin}${BASE}/`);
  await videoCard(page, "Harbor Lights").first().click();
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: /Delete/ }).click();
  await page.getByRole("dialog").getByRole("button").last().click();
  await expect(
    page.getByText("Moved “Harbor Lights” to the trash")
  ).toBeVisible();
  await page.goto(`${front.origin}${BASE}/settings?tab=library&find=trash`);
  // The page of the video that is gone asked for it once more, while it left.
  front.refused.length = 0;
  await page.getByRole("button", { name: "Show videos in the trash" }).click();
  await expect(
    page.getByRole("list", { name: "Videos in the trash" })
  ).toContainText("Harbor Lights");
  await expect.poll(() => brokenPictures(page)).toEqual([]);
  expect(unexpected(front)).toEqual([]);
});

test("a theme keeps its page background at the base path", async ({
  signedIn: page,
  front,
}) => {
  await page.goto(`${front.origin}${BASE}/`);
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  await page.addStyleTag({ content: ":root { --ink-950: 250 240 230; }" });
  await expect(page.locator("body")).toHaveCSS(
    "background-color",
    "rgb(250, 240, 230)"
  );
});

test("the links Horde hands out carry the base path", async ({
  signedIn: page,
  front,
}) => {
  const home = `${front.origin}${BASE}`;
  await page.goto(`${home}/account`);
  await page.getByRole("button", { name: "Make a link" }).click();
  await page.getByRole("button", { name: "Make link" }).click();
  await expect(page.getByLabel("Invite link", { exact: true })).toHaveValue(
    new RegExp(`^${home}/join\\?token=.+`)
  );

  await page.goto(`${home}/download`);
  await page.getByRole("button", { name: "Send links via bookmark" }).click();
  expect(
    await page.getByRole("link", { name: "Send to Horde" }).getAttribute("href")
  ).toContain(`${home}/download?url=`);

  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.goto(`${home}/`);
  await videoCard(page, "Cedar Notes").first().click();
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Copy link" }).click();
  await expect(page.getByText("Link copied")).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    front.origin + at(page)
  );

  await page.goto(`${home}/settings?tab=system`);
  await page.getByRole("button", { name: "Create token" }).click();
  await expect(page.getByLabel("Metrics address", { exact: true })).toHaveText(
    `${home}/api/metrics`
  );

  const manifest = await page.request.get(`${home}/manifest.json`);
  expect(await manifest.json()).toMatchObject({
    id: "/horde/",
    start_url: "/horde/",
    scope: "/horde/",
    share_target: { action: "/horde/download" },
  });
});

test("the custom CSS editor names the base path, and warns when an address leaves it out", async ({
  signedIn: page,
  front,
}) => {
  await page.goto(`${front.origin}${BASE}/settings?tab=appearance`);
  await page.getByRole("switch", { name: "Enable custom CSS" }).click();
  const box = page.getByLabel("Custom CSS", { exact: true });
  const note = page.getByRole("status").filter({ hasText: "/horde/api/" });
  await expect(note).toHaveText(
    /^Write the address of a picture or font from Horde/
  );
  await box.fill("body { background: url(/api/backgrounds/x.webp); }");
  await expect(note).toHaveText(/^An address in this CSS leaves out \/horde/);
  // It is not Horde that is asked for that picture.
  await expect
    .poll(() => front.strays)
    .toEqual(["GET /api/backgrounds/x.webp"]);
  front.strays.length = 0;
  await box.fill("body { background: url(/horde/api/backgrounds/x.webp); }");
  await expect(note).toHaveText(
    /^Write the address of a picture or font from Horde/
  );
});

/** Wait until the service worker answers for the page. */
async function workerInCharge(page: Page) {
  await page.evaluate(() => navigator.serviceWorker.ready);
  await page.reload();
  await expect
    .poll(() => page.evaluate(() => !!navigator.serviceWorker.controller))
    .toBe(true);
}

async function goOffline(context: BrowserContext, front: PathProxy) {
  await context.setOffline(true);
  await front.close();
}

test("a video saved to the device plays without a connection", async ({
  signedIn: page,
  front,
  context,
}) => {
  await expect(videoCard(page, "Harbor Lights").first()).toBeVisible();
  await workerInCharge(page);
  const worker = await page.evaluate(async () =>
    (await navigator.serviceWorker.getRegistrations()).map((r) => r.scope)
  );
  expect(worker).toEqual([`${front.origin}${BASE}/`]);

  await videoCard(page, "Harbor Lights").first().click();
  const button = page.locator("[data-horde='download-button']");
  await expect(button).toHaveAttribute("data-status", "none");
  await saveToDevice(page);
  await expect(button).toHaveAttribute("data-status", "saved", {
    timeout: 45_000,
  });
  await page.goto(`${front.origin}${BASE}/offline`);
  const saved = page.locator('a[href^="/horde/watch/"]').first();
  await expect(saved).toBeVisible();

  await goOffline(context, front);
  await page.reload();
  await expect(saved).toBeVisible();
  await saved.click();
  await expect
    .poll(() =>
      page
        .locator("video")
        .first()
        .evaluate((v: HTMLVideoElement) => {
          v.muted = true;
          void v.play();
          return v.currentTime;
        })
    )
    .toBeGreaterThan(0.2);
  expect(at(page)).toMatch(/^\/horde\/watch\/\d+/);
});

test("Horde's own port still works: it leads to the base path", async ({
  page,
  front,
}) => {
  void front;
  await page.goto(`${server}/watch/1?t=3`);
  await expect(page.getByLabel("Username")).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/horde/login");
  await signIn(page);
  await expect.poll(() => at(page)).toMatch(/^\/horde\/watch\/1\?t=3/);
  await page.goto(server);
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  expect(at(page)).toBe("/horde/");

  // Capitals in the path are corrected, and a wrong address is named in full.
  await page.goto(`${server}/Horde/nothing`);
  await expect(page.getByText("/horde/nothing", { exact: true })).toBeVisible();
});

test("a path that Horde was not told about says so on the page", async ({
  page,
  front,
}) => {
  const hint = () =>
    page.evaluate(() => {
      const { visibility, content } = getComputedStyle(
        document.getElementById("root")!,
        "::after"
      );
      return visibility === "visible" ? content : null;
    });
  // Horde at the root of its port, and the proxy serves it at a path.
  front.route({ target: `http://127.0.0.1:${appPort}`, base: "/video" });
  await page.goto(`${front.origin}/video/`);
  expect(await hint()).toBeNull();
  await expect.poll(hint).toContain("set HORDE_BASE_PATH to /video");
  // Set to one path, served at another that the proxy takes off.
  front.route({ target: server, base: "/video", strip: true });
  await page.goto(`${front.origin}/video/`);
  await expect.poll(hint).toContain(`it is set to ${BASE} `);
  // Its scripts were looked for where they are not.
  expect(front.strays.length).toBeGreaterThan(0);
  front.strays.length = 0;
});

/**
 * Horde moves within one address, with a browser that has used it: its service
 * worker answers for the old place from its cache, and never asks the server
 * for a page. Left alone it would show the old app for good, for every app at
 * the address if Horde had been at the root.
 */
test.describe("a browser that knew Horde elsewhere at the address", () => {
  const atRoot = { target: `http://127.0.0.1:${appPort}`, base: "" };
  const workers = (page: Page) =>
    page.evaluate(async () =>
      (await navigator.serviceWorker.getRegistrations()).map((r) => r.scope)
    );
  /** Use the app until its worker answers for the page. */
  const settleIn = async (page: Page, url: string) => {
    await page.goto(url);
    await signIn(page);
    await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
    await workerInCharge(page);
  };

  test("finds it at the path, and the other app at the root", async ({
    page,
    front,
  }) => {
    front.route(atRoot);
    await settleIn(page, `${front.origin}/`);
    expect(await workers(page)).toEqual([`${front.origin}/`]);

    // As the guide says: the old worker's own script still goes to Horde.
    front.route({ target: server, base: BASE, also: ["/sw.js"] });
    await page.goto(`${front.origin}${BASE}/`);
    await expect(page.locator('meta[name="horde-base-path"]')).toHaveCount(1);
    await expect(page.getByLabel("Username")).toBeVisible();
    await signIn(page);
    await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
    expect(at(page)).toBe("/horde/");
    await expect.poll(() => workers(page)).toEqual([`${front.origin}${BASE}/`]);

    await page.goto(`${front.origin}/`);
    await expect(page).toHaveTitle("Another app");
    front.strays.length = 0;
  });

  test("finds the other app also when the proxy lacks that rule", async ({
    page,
    front,
  }) => {
    front.route(atRoot);
    await settleIn(page, `${front.origin}/`);
    front.route({ target: server, base: BASE });

    // Wherever they go first at the address, Horde steps aside.
    await page.goto(`${front.origin}/`);
    await expect(page).toHaveTitle("Another app");
    expect(await workers(page)).toEqual([]);
    await page.goto(`${front.origin}${BASE}/`);
    await expect(page.locator('meta[name="horde-base-path"]')).toHaveCount(1);
    await expect(page.getByLabel("Username")).toBeVisible();
    front.strays.length = 0;
  });

  test("finds the path itself when the proxy lacks that rule", async ({
    page,
    front,
  }) => {
    front.route(atRoot);
    await settleIn(page, `${front.origin}/`);
    front.route({ target: server, base: BASE });
    await page.goto(`${front.origin}${BASE}/`);
    await expect(page.locator('meta[name="horde-base-path"]')).toHaveCount(1);
    await expect(page.getByLabel("Username")).toBeVisible();
    front.strays.length = 0;
  });

  test("is led to the path on Horde's own port", async ({ page, front }) => {
    front.route(atRoot);
    await settleIn(page, `${front.origin}/`);
    front.route({ target: server, base: "" });
    await page.goto(`${front.origin}/history`);
    await expect
      .poll(() => at(page))
      .toMatch(/^\/horde\/login\?next=%2Fhistory/);
    await signIn(page);
    await expect(
      page.getByRole("heading", { name: "History", level: 1 })
    ).toBeVisible();
    await expect.poll(() => workers(page)).toEqual([`${front.origin}${BASE}/`]);
  });

  test("is not kept at a path that is gone", async ({ page, front }) => {
    await settleIn(page, `${front.origin}${BASE}/`);
    front.route(atRoot);
    await page.goto(`${front.origin}${BASE}/`);
    await expect(page.locator('meta[name="horde-base-path"]')).toHaveCount(0);
    await expect
      .poll(() => workers(page))
      .not.toContain(`${front.origin}${BASE}/`);
    await page.goto(`${front.origin}/`);
    await expect(page.getByLabel("Username")).toBeVisible();
  });
});
