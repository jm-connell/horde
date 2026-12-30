import type { APIRequestContext, Page } from "@playwright/test";
import { ACCOUNTS, storageStatePath } from "./accounts";
import {
  CSRF_HEADERS,
  expect,
  saveToDevice,
  settled,
  signInWithForm,
  test,
} from "./fixtures";

const TITLE = "Harbor Lights";
const ADMIN = ACCOUNTS.admin;
const MEMBER = ACCOUNTS.member;

/** The account actions: a dropdown on wide screens (these specs run on desktop). */
async function signOut(page: Page) {
  await page.locator('[data-horde="account-menu"]').click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
}

async function signInAs(
  page: Page,
  account: { username: string; password: string }
) {
  await signInWithForm(page, account.username, account.password);
  await expect(page.locator('[data-horde="account-menu"]')).toContainText(
    account.username
  );
}

/** The seeded video's id, from the API. */
async function videoId(page: Page, title = TITLE): Promise<number> {
  const list = await page.request.get("/api/videos?limit=100");
  const items: { id: number; title: string }[] = (await list.json()).items;
  const id = items.find((v) => v.title === title)?.id;
  expect(id, `video "${title}" not in /api/videos`).toBeTruthy();
  return id as number;
}

/** What this browser has saved for offline viewing, read from its IndexedDB. */
async function savedVideos(page: Page) {
  return page.evaluate(
    () =>
      new Promise<{ videoId: number; status: string; owner?: number }[]>(
        (resolve, reject) => {
          const open = indexedDB.open("horde-offline");
          open.onerror = () => reject(open.error);
          open.onsuccess = () => {
            const all = open.result
              .transaction("items")
              .objectStore("items")
              .getAll();
            all.onerror = () => reject(all.error);
            all.onsuccess = () => resolve(all.result);
          };
        }
      )
  );
}

/** The accounts this browser knows, and whether each has a password check value. */
async function deviceAccountRows(page: Page) {
  return page.evaluate(
    () =>
      new Promise<{ userId: number; username: string; verifier?: unknown }[]>(
        (resolve, reject) => {
          const open = indexedDB.open("horde-offline");
          open.onerror = () => reject(open.error);
          open.onsuccess = () => {
            const all = open.result
              .transaction("deviceAccounts")
              .objectStore("deviceAccounts")
              .getAll();
            all.onerror = () => reject(all.error);
            all.onsuccess = () => resolve(all.result);
          };
        }
      )
  );
}

async function verifierOf(page: Page, username: string) {
  const row = (await deviceAccountRows(page)).find(
    (a) => a.username === username
  );
  return row?.verifier;
}

/** The prompt shown when a private account saves its first download. */
const SETUP_DIALOG = "Open your private downloads offline";

async function confirmUnlockSetup(page: Page, password: string) {
  const dialog = page.getByRole("dialog", { name: SETUP_DIALOG });
  await expect(dialog).toBeVisible();
  await dialog.getByLabel("Your password").fill(password);
  await dialog.getByRole("button", { name: "Confirm" }).click();
  await expect(dialog).toHaveCount(0);
  await settled(page);
}

/** Save the video for offline viewing from the watch page. */
async function saveForOffline(page: Page, id: number) {
  await page.goto(`/watch/${id}`);
  await saveToDevice(page);
  await expect
    .poll(async () => (await savedVideos(page)).map((v) => v.status), {
      timeout: 45_000,
    })
    .toEqual(["complete"]);
}

async function setSharing(page: Page, share: boolean, password?: string) {
  await page.goto("/account");
  const box = page.getByLabel(
    "Let other accounts on a shared device watch videos I save there"
  );
  await expect(box).toBeVisible();
  if (share) {
    await box.click();
  } else {
    await box.uncheck();
    await page.getByLabel("Your password").fill(password ?? "");
    await page
      .getByRole("button", { name: "Keep my downloads private" })
      .click();
  }
  await expect(box).toBeChecked({ checked: share });
  await expect(
    page.getByText(/Your downloads are private|Other accounts can see/)
  ).toBeVisible();
}

test.describe("sharing offline downloads between accounts", () => {
  // These tests sign accounts out, which ends the session; the seeded
  // browser state's session must survive for the other specs, so every test
  // signs in through the form for a session of its own.
  test.use({ storageState: { cookies: [], origins: [] } });

  test.beforeEach(async ({ page }) => {
    await page.goto("/login");
    await signInAs(page, ADMIN);
  });

  test("a private download is hidden from the next account and unlocks offline", async ({
    page,
    context,
  }) => {
    test.setTimeout(150_000);
    const id = await videoId(page);
    const offlinePage = page.locator("[data-horde='offline-page']");
    const notice = page.locator("[data-horde='private-downloads-notice']");

    await test.step("admin keeps downloads private and saves a video", async () => {
      await page.goto("/");
      await page.evaluate(() => navigator.serviceWorker.ready);
      await setSharing(page, false, ADMIN.password);
      // Signing in left no password check value: nothing of admin's is here yet.
      expect(await verifierOf(page, "admin")).toBeUndefined();
      await saveForOffline(page, id);
      // The first download asks to confirm the password, once.
      await confirmUnlockSetup(page, ADMIN.password);
      expect(await verifierOf(page, "admin")).toBeDefined();
      // Stamped with the account that saved it.
      expect((await savedVideos(page))[0].owner).toBeGreaterThan(0);
    });

    await test.step("the next account sees a notice, not the video", async () => {
      await page.goto("/account");
      await signOut(page);
      await signInAs(page, MEMBER);
      await page.goto("/offline");
      await expect(offlinePage).toBeVisible();
      await expect(offlinePage.getByText(TITLE)).toHaveCount(0);
      await expect(notice).toContainText(
        "1 video saved by admin on this device is private. Switch to admin to watch it."
      );
      await expect(
        notice.getByRole("button", { name: "Switch account" })
      ).toBeVisible();
    });

    await test.step("the video is not offered as already saved to the next account", async () => {
      await page.goto(`/watch/${id}`);
      await expect(
        page.locator("[data-horde='download-button']")
      ).toHaveAttribute("data-status", "none");
    });

    await test.step("offline, the owner's password unlocks it", async () => {
      await page.goto("/offline");
      await expect(notice).toBeVisible();
      await context.setOffline(true);
      await page.reload();
      await expect(
        page.locator("[data-horde='connection-tag']")
      ).toHaveAttribute("data-status", "offline", { timeout: 25_000 });
      await expect(notice).toContainText("Unlock admin to watch it.");
      await expect(
        notice.getByRole("button", { name: "Switch account" })
      ).toHaveCount(0);

      await notice.getByRole("button", { name: "Unlock" }).click();
      await page.getByLabel("Password for admin").fill("not-the-password");
      await page.getByRole("button", { name: "Unlock", exact: true }).click();
      await expect(
        page.getByText("That password doesn’t match.")
      ).toBeVisible();

      await page.getByLabel("Password for admin").fill(ADMIN.password);
      await page.getByRole("button", { name: "Unlock", exact: true }).click();
      await expect(offlinePage.getByText(TITLE)).toBeVisible();
      await expect(notice).toContainText("Unlocked for admin");
      await expect(page.locator('[data-horde="account-menu"]')).toContainText(
        "admin (offline)"
      );
    });

    await test.step("back online, the server's session wins again", async () => {
      await context.setOffline(false);
      const tag = page.locator("[data-horde='connection-tag']");
      await tag.click({ timeout: 3_000 }).catch(() => {});
      await expect(tag).toHaveCount(0, { timeout: 30_000 });
      await expect(page.locator('[data-horde="account-menu"]')).toContainText(
        "member"
      );
      await expect(
        page.locator('[data-horde="account-menu"]')
      ).not.toContainText("offline");
      await expect(notice).toBeVisible();
    });

    await test.step("online, Switch account signs out with the name filled in", async () => {
      await notice.getByRole("button", { name: "Switch account" }).click();
      await expect(page).toHaveURL(/\/login\?username=admin$/);
      await expect(page.getByLabel("Username")).toHaveValue("admin");
    });
  });

  test("cancelling the password prompt still saves the download and the Offline page offers the setup", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const id = await videoId(page);
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    await setSharing(page, false, ADMIN.password);

    await saveForOffline(page, id);
    const dialog = page.getByRole("dialog", { name: SETUP_DIALOG });
    await expect(dialog).toBeVisible();
    // A wrong password is refused by the server and nothing is kept.
    await dialog.getByLabel("Your password").fill("not-the-password");
    await dialog.getByRole("button", { name: "Confirm" }).click();
    await expect(dialog.getByText("That isn’t your password.")).toBeVisible();
    await dialog.getByRole("button", { name: "Not now" }).click();
    await expect(dialog).toHaveCount(0);
    await settled(page);
    expect(await verifierOf(page, "admin")).toBeUndefined();
    expect((await savedVideos(page)).map((v) => v.status)).toEqual([
      "complete",
    ]);

    await page.goto("/offline");
    const hint = page.locator("[data-horde='offline-unlock-hint']");
    await expect(hint).toContainText("Offline unlock isn’t set up");
    await hint.getByRole("button", { name: "Set up offline unlock" }).click();
    await confirmUnlockSetup(page, ADMIN.password);
    await expect(hint).toHaveCount(0);
    expect(await verifierOf(page, "admin")).toBeDefined();
  });

  test("the password check value goes with the last download and stays across sign-outs", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const id = await videoId(page);
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    await setSharing(page, false, ADMIN.password);
    await saveForOffline(page, id);
    await confirmUnlockSetup(page, ADMIN.password);

    // Signing out, and another account signing in, leave it for the owner.
    await signOut(page);
    await signInAs(page, MEMBER);
    expect(await verifierOf(page, "admin")).toBeDefined();
    // The member has no downloads here: nothing of theirs is kept.
    expect(await verifierOf(page, "member")).toBeUndefined();
    // Signing in again keeps it fresh, since the downloads are still here.
    await signOut(page);
    await signInAs(page, ADMIN);
    expect(await verifierOf(page, "admin")).toBeDefined();

    await page.goto("/offline");
    await page
      .getByRole("button", { name: `Remove ${TITLE} from this device` })
      .click();
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(
      page.locator("[data-horde='offline-page']").getByText(TITLE)
    ).toHaveCount(0);
    await expect.poll(() => verifierOf(page, "admin")).toBeUndefined();
    // The account itself is remembered.
    expect((await deviceAccountRows(page)).map((a) => a.username)).toContain(
      "admin"
    );
  });

  test("sharing again shows the video to the next account as saved by its owner", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const id = await videoId(page);

    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    await saveForOffline(page, id);

    // Shared by default: the next account sees it straight away.
    await signOut(page);
    await signInAs(page, MEMBER);
    await page.goto("/offline");
    const offlinePage = page.locator("[data-horde='offline-page']");
    await expect(offlinePage.getByText(TITLE)).toBeVisible();
    await expect(offlinePage.getByText("Saved by admin")).toBeVisible();
    await expect(
      page.locator("[data-horde='private-downloads-notice']")
    ).toHaveCount(0);

    // Private, then shared again: the device follows the owner's last choice.
    await signOut(page);
    await signInAs(page, ADMIN);
    await setSharing(page, false, ADMIN.password);
    await signOut(page);
    await signInAs(page, MEMBER);
    await page.goto("/offline");
    await expect(offlinePage.getByText(TITLE)).toHaveCount(0);
    await signOut(page);
    await signInAs(page, ADMIN);
    await setSharing(page, true);
    await signOut(page);
    await signInAs(page, MEMBER);
    await page.goto("/offline");
    await expect(offlinePage.getByText(TITLE)).toBeVisible();
    await expect(offlinePage.getByText("Saved by admin")).toBeVisible();

    // Anyone who can see a shared download can remove it.
    await page
      .getByRole("button", { name: `Remove ${TITLE} from this device` })
      .click();
    await page.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(offlinePage.getByText(TITLE)).toHaveCount(0);
  });

  test("the private downloads of a removed account can be deleted unseen", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    const id = await videoId(page);
    const kid = { username: "kid", password: "kid-password-1" };
    const created = await page.request.post("/api/users", {
      headers: CSRF_HEADERS,
      data: { ...kid, share_downloads: false },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    const kidId = ((await created.json()) as { id: number }).id;

    await signOut(page);
    await signInAs(page, kid);
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    await saveForOffline(page, id);
    await confirmUnlockSetup(page, kid.password);
    await signOut(page);

    // While the account exists, only its owner may delete them.
    await signInAs(page, MEMBER);
    await page.goto("/offline");
    const offlinePage = page.locator("[data-horde='offline-page']");
    const notice = page.locator("[data-horde='private-downloads-notice']");
    await expect(notice).toContainText("Switch to kid to watch it.");
    await expect(notice.getByRole("button", { name: "Delete" })).toHaveCount(0);
    await signOut(page);

    await signInAs(page, ADMIN);
    const removed = await page.request.delete(`/api/users/${kidId}`, {
      headers: CSRF_HEADERS,
    });
    expect(removed.ok(), await removed.text()).toBeTruthy();
    await signOut(page);

    await signInAs(page, MEMBER);
    await page.goto("/offline");
    await expect(notice).toContainText(
      "1 private video on this device is left from kid, whose account was removed."
    );
    await expect(
      notice.getByRole("button", { name: "Switch account" })
    ).toHaveCount(0);
    expect(await verifierOf(page, "kid")).toBeUndefined();
    // Still not theirs to see.
    await expect(offlinePage.getByText(TITLE)).toHaveCount(0);

    await notice.getByRole("button", { name: "Delete" }).click();
    const ask = page.getByRole("dialog", { name: "Delete 1 private video?" });
    await expect(ask).not.toContainText(TITLE);
    await ask.getByRole("button", { name: "Delete" }).click();
    await expect(notice).toHaveCount(0);
    expect(await savedVideos(page)).toEqual([]);
    const cached = await page.evaluate(async () => {
      const cache = await caches.open("horde-offline-media-v1");
      return (await cache.keys()).length;
    });
    expect(cached).toBe(0);
  });

  test("turning sharing off asks for the right password", async ({ page }) => {
    await page.goto("/account");
    const box = page.getByLabel(
      "Let other accounts on a shared device watch videos I save there"
    );
    const pending = page.getByText("Not private yet");
    await expect(pending).toHaveCount(0);
    await box.uncheck();
    await expect(pending).toBeVisible();
    await page.getByLabel("Your password").fill("wrong-password");
    await page
      .getByRole("button", { name: "Keep my downloads private" })
      .click();
    await expect(page.getByText("Current password is incorrect")).toBeVisible();
    await expect(pending).toBeVisible();
    const me = await page.request.get("/api/auth/state");
    expect((await me.json()).user.share_downloads).toBe(true);
  });

  test("an administrator sets sharing when adding and editing a user", async ({
    page,
  }) => {
    await page.goto("/account");
    await page.getByRole("button", { name: "Add a user" }).click();
    await page.getByLabel("Username").fill("kid");
    await page.getByLabel("Password", { exact: true }).fill("kid-password-1");
    const box = page.getByLabel(
      "Let other accounts on a shared device watch videos this account saves"
    );
    await expect(box).toBeChecked();
    await box.uncheck();
    await page.getByRole("button", { name: "Add user" }).click();
    await expect(page.getByText("Created kid")).toBeVisible();

    const row = page.locator("[data-horde='user-row']", { hasText: "kid" });
    await row.getByRole("button", { name: "Edit kid" }).click();
    const edit = row.getByLabel(
      "Let other accounts on a shared device watch videos this account saves"
    );
    await expect(edit).not.toBeChecked();
    await edit.click();
    await expect(page.getByText("kid’s downloads are shared")).toBeVisible();
    const users = await page.request.get("/api/users");
    const kid = (await users.json()).find(
      (u: { username: string }) => u.username === "kid"
    );
    expect(kid.share_downloads).toBe(true);
  });
});

/** Harbor Lights is Northwind's; the limited account may watch only Kiln. */
const ALLOWED_TITLE = "Kiln fire";

test.describe("parental limits and the videos saved on a device", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  /** The administrator, on another device. */
  let admin: APIRequestContext;

  test.beforeEach(async ({ page, playwright, baseURL }) => {
    admin = await playwright.request.newContext({
      baseURL,
      storageState: storageStatePath("admin"),
      extraHTTPHeaders: CSRF_HEADERS,
    });
    await page.goto("/login");
  });

  test.afterEach(async () => {
    await limitMember(null);
    await admin.dispose();
  });

  async function limitMember(channels: string[] | null) {
    const users: { id: number; username: string }[] = await (
      await admin.get("/api/users")
    ).json();
    const id = users.find((u) => u.username === MEMBER.username)!.id;
    const res = await admin.put(`/api/users/${id}/allowed-channels`, {
      data: { channels: channels?.map((name) => ({ name })) ?? null },
    });
    expect(res.ok(), await res.text()).toBeTruthy();
  }

  async function saveBoth(page: Page) {
    const ids = [await videoId(page), await videoId(page, ALLOWED_TITLE)];
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    for (const id of ids) {
      await page.goto(`/watch/${id}`);
      await saveToDevice(page);
      await expect
        .poll(
          async () =>
            (await savedVideos(page)).find((v) => v.videoId === id)?.status,
          { timeout: 45_000 }
        )
        .toBe("complete");
    }
    return { harbor: ids[0], kiln: ids[1] };
  }

  /** What an address typed on this device answers (0: nothing). */
  const answer = (page: Page, path: string) =>
    page.evaluate(
      (url) =>
        fetch(url).then(
          (r) => r.status,
          () => 0
        ),
      path
    );

  async function goOffline(page: Page) {
    await page.context().setOffline(true);
    await page.reload();
    await expect(page.locator("[data-horde='connection-tag']")).toHaveAttribute(
      "data-status",
      "offline",
      { timeout: 25_000 }
    );
  }

  async function goOnline(page: Page) {
    await page.context().setOffline(false);
    const tag = page.locator("[data-horde='connection-tag']");
    await tag.click({ timeout: 3_000 }).catch(() => {});
    await expect(tag).toHaveCount(0, { timeout: 30_000 });
  }

  const saved = (page: Page, title: string) =>
    page.locator("[data-horde='offline-page']").getByText(title);

  test("a limited account sees nothing of what others saved from other channels", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await limitMember(["Kiln"]);
    await signInAs(page, ADMIN);
    const { harbor, kiln } = await saveBoth(page);
    expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(200);
    await signOut(page);

    await test.step("nobody signed in is handed a saved video", async () => {
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(401);
    });

    await test.step("online", async () => {
      await signInAs(page, MEMBER);
      await page.goto("/offline");
      await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
      await expect(saved(page, "Saved by admin")).toHaveCount(1);
      await expect(saved(page, TITLE)).toHaveCount(0);
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(404);
      expect(await answer(page, `/api/videos/${kiln}/stream`)).toBe(200);
    });

    await test.step("in airplane mode", async () => {
      await goOffline(page);
      await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
      await expect(saved(page, TITLE)).toHaveCount(0);
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(0);
      expect(await answer(page, `/api/videos/${kiln}/stream`)).toBe(200);
      await page.goto(`/watch/${harbor}`);
      // The same words as for any video that is not saved here.
      await expect(
        page.getByText("this video isn’t saved on this device")
      ).toBeVisible();
      await expect(page.locator("video")).toHaveCount(0);
      await page.goto(`/watch/${kiln}`);
      await expect(
        page.getByRole("heading", { name: ALLOWED_TITLE })
      ).toBeVisible();
      await goOnline(page);
    });

    await test.step("the owner still has all of it", async () => {
      await page.goto("/account");
      await signOut(page);
      await signInAs(page, ADMIN);
      await page.goto("/offline");
      await expect(saved(page, TITLE)).toBeVisible();
      await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(200);
    });

    await test.step("private ones of other channels are not even counted", async () => {
      await setSharing(page, false, ADMIN.password);
      await signOut(page);
      await signInAs(page, MEMBER);
      await page.goto("/offline");
      await expect(
        page.locator("[data-horde='private-downloads-notice']")
      ).toContainText("1 video saved by admin on this device is private.");
      await expect(saved(page, ALLOWED_TITLE)).toHaveCount(0);
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(404);
    });
  });

  test("taking a channel away hides the account's own copies until it is back", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await signInAs(page, MEMBER);
    const { harbor } = await saveBoth(page);
    await page.goto("/offline");
    await expect(saved(page, TITLE)).toBeVisible();

    await limitMember(["Kiln"]);
    // Whatever page is open next, the limits of the last contact count offline.
    await page.goto("/playlists");
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await goOffline(page);
    await page.goto("/offline");
    await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
    await expect(saved(page, TITLE)).toHaveCount(0);
    expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(0);
    // Hidden, not deleted.
    expect(await savedVideos(page)).toHaveLength(2);

    // Given back while the app stays open: it asks once it is online again.
    await limitMember(["Kiln", "Northwind"]);
    await goOnline(page);
    await expect(saved(page, TITLE)).toBeVisible();
    expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(200);

    // Taken away again with the app open and the video in the mini player:
    // opening the Offline page asks.
    await saved(page, TITLE).click();
    await expect(page).toHaveURL(new RegExp(`/watch/${harbor}$`));
    await expect(page.locator("video")).toHaveCount(1);
    await page.getByRole("link", { name: "Home", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Home" })).toBeVisible();
    await expect(page.locator("video")).toHaveCount(1);
    await limitMember(["Kiln"]);
    await page.getByRole("link", { name: /^Offline/ }).click();
    await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
    await expect(saved(page, TITLE)).toHaveCount(0);
    await expect(page.locator("video")).toHaveCount(0);
  });

  test("an account unlocked with no connection keeps its limits", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await signInAs(page, MEMBER);
    await setSharing(page, false, MEMBER.password);
    const { harbor, kiln } = await saveBoth(page);
    await page.goto("/offline");
    await page.getByRole("button", { name: "Set up offline unlock" }).click();
    await confirmUnlockSetup(page, MEMBER.password);
    await limitMember(["Kiln"]);
    await page.goto("/account");
    await signOut(page);

    await signInAs(page, ACCOUNTS.viewer);
    await page.goto("/offline");
    const notice = page.locator("[data-horde='private-downloads-notice']");
    await expect(notice).toBeVisible();
    await goOffline(page);
    await notice.getByRole("button", { name: "Unlock" }).click();
    await page.getByLabel("Password for member").fill(MEMBER.password);
    await page.getByRole("button", { name: "Unlock", exact: true }).click();
    await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
    await expect(saved(page, TITLE)).toHaveCount(0);
    expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(0);
    expect(await answer(page, `/api/videos/${kiln}/stream`)).toBe(200);
  });

  test("the owner can unlock while a limited account is signed in", async ({
    page,
  }) => {
    test.setTimeout(150_000);
    await limitMember(["Kiln"]);
    await signInAs(page, ADMIN);
    await setSharing(page, false, ADMIN.password);
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    await saveForOffline(page, await videoId(page));
    await confirmUnlockSetup(page, ADMIN.password);
    await page.goto("/account");
    await signOut(page);

    await signInAs(page, MEMBER);
    await page.goto("/offline");
    const notice = page.locator("[data-horde='private-downloads-notice']");
    await expect(
      page.getByText("Nothing saved here that you can watch")
    ).toBeVisible();
    // Online the owner signs in: the video is not mentioned at all.
    await expect(notice).toHaveCount(0);

    await goOffline(page);
    await expect(notice).toContainText("Unlock admin");
    // Neither what it is nor how many.
    await expect(notice).not.toContainText(TITLE);
    await expect(notice).not.toContainText(/\d/);
    await notice.getByRole("button", { name: "Unlock" }).click();
    await page.getByLabel("Password for admin").fill(ADMIN.password);
    await page.getByRole("button", { name: "Unlock", exact: true }).click();
    await expect(saved(page, TITLE)).toBeVisible();

    // And hands the device back.
    const menu = page.locator('[data-horde="account-menu"]');
    await expect(menu).toContainText("admin (offline)");
    await notice.getByRole("button", { name: "Lock again" }).click();
    await expect(menu).toHaveText(/member$/);
    await expect(saved(page, TITLE)).toHaveCount(0);
    await expect(notice).toContainText("Unlock admin");

    // Only the server can end a session: nobody is shut out meanwhile.
    await menu.click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await expect(
      page.getByText("Signing out needs a connection to Horde")
    ).toBeVisible();
    await expect(menu).toHaveText(/member$/);
    await expect(notice).toBeVisible();
  });

  /** Leave no room to store anything more (what is stored stays). */
  async function fillDevice(page: Page) {
    const cdp = await page.context().newCDPSession(page);
    await cdp.send("Storage.overrideQuotaForOrigin", {
      origin: new URL(page.url()).origin,
      quotaSize: 1000,
    });
  }

  test("a full device plays what is saved, within the limits", async ({
    page,
  }) => {
    test.setTimeout(180_000);
    await limitMember(["Kiln"]);
    await signInAs(page, ADMIN);
    const { harbor, kiln } = await saveBoth(page);
    await page.goto("/account");
    await signOut(page);
    await signInAs(page, MEMBER);
    await page.goto("/account");
    await signOut(page);
    await signInAs(page, ADMIN);
    await fillDevice(page);

    await test.step("whoever was here before the device was full", async () => {
      await goOffline(page);
      await page.goto("/offline");
      await expect(saved(page, TITLE)).toBeVisible();
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(200);
      await goOnline(page);
    });

    await test.step("an account that signs in afterwards", async () => {
      await page.goto("/account");
      await signOut(page);
      await signInAs(page, MEMBER);
      await goOffline(page);
      await page.goto("/offline");
      await expect(saved(page, ALLOWED_TITLE)).toBeVisible();
      expect(await answer(page, `/api/videos/${kiln}/stream`)).toBe(200);
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(0);
      await saved(page, ALLOWED_TITLE).click();
      await expect
        .poll(() =>
          page.evaluate(() => document.querySelector("video")?.duration ?? 0)
        )
        .toBeGreaterThan(0);
      await goOnline(page);
      await page.goto("/account");
      await signOut(page);
      await signInAs(page, ADMIN);
      await goOffline(page);
      await page.goto("/offline");
      await expect(saved(page, TITLE)).toBeVisible();
      expect(await answer(page, `/api/videos/${harbor}/stream`)).toBe(200);
    });
  });

  test("the tab in front decides who uses the device", async ({
    page,
    context,
  }) => {
    test.setTimeout(180_000);
    await signInAs(page, ADMIN);
    await setSharing(page, false, ADMIN.password);
    const { harbor } = await saveBoth(page);
    await page.goto("/offline");
    await page.getByRole("button", { name: "Set up offline unlock" }).click();
    await confirmUnlockSetup(page, ADMIN.password);
    await page.goto("/account");
    await signOut(page);
    await limitMember(["Kiln"]);
    await signInAs(page, MEMBER);
    await page.goto("/offline");

    // The owner unlocks in another tab while there is no connection.
    const other = await context.newPage();
    await other.goto("/offline");
    await goOffline(other);
    await other
      .locator("[data-horde='private-downloads-notice']")
      .getByRole("button", { name: "Unlock" })
      .click();
    await other.getByLabel("Password for admin").fill(ADMIN.password);
    await other.getByRole("button", { name: "Unlock", exact: true }).click();
    await expect(saved(other, TITLE)).toBeVisible();
    await expect
      .poll(() => answer(other, `/api/videos/${harbor}/stream`))
      .toBe(200);
    await other.close();

    await goOnline(page);
    await expect(page.locator('[data-horde="account-menu"]')).toContainText(
      "member"
    );
    await expect
      .poll(() => answer(page, `/api/videos/${harbor}/stream`))
      .toBe(404);
  });

  test("a typed address plays nothing once the session is gone", async ({
    page,
    context,
  }) => {
    test.setTimeout(120_000);
    await signInAs(page, ADMIN);
    const { harbor } = await saveBoth(page);
    // The session ends while no page of Horde is open to notice it.
    await page.goto("about:blank");
    await context.clearCookies();
    const answered = await page.goto(`/api/videos/${harbor}/stream`);
    expect(answered?.status()).toBe(401);
  });

  test("a running download waits when another account signs in", async ({
    page,
    context,
  }) => {
    test.setTimeout(150_000);
    await limitMember(["Kiln"]);
    await signInAs(page, ADMIN);
    const harbor = await videoId(page);
    await page.goto("/");
    await page.evaluate(() => navigator.serviceWorker.ready);
    let release = () => {};
    const signedInAsMember = new Promise<void>((resolve) => {
      release = resolve;
    });
    await context.route(`**/api/videos/${harbor}/stream*`, async (route) => {
      await signedInAsMember;
      await route.continue().catch(() => {});
    });
    await page.goto(`/watch/${harbor}`);
    await saveToDevice(page);
    const status = async () => (await savedVideos(page))[0]?.status;
    await expect.poll(status).toBe("downloading");

    const other = await context.newPage();
    await other.goto("/account");
    await signOut(other);
    await signInAs(other, MEMBER);
    release();
    await expect.poll(status).not.toBe("downloading");
    expect(await status()).toBe("queued");

    // It goes on for the account that asked for it.
    await other.goto("/account");
    await signOut(other);
    await signInAs(other, ADMIN);
    await other.goto("/offline");
    await expect.poll(status, { timeout: 45_000 }).toBe("complete");
  });
});
