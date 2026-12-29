import type { Page } from "@playwright/test";
import { ACCOUNTS } from "./accounts";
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
async function videoId(page: Page): Promise<number> {
  const list = await page.request.get("/api/videos?limit=100");
  const items: { id: number; title: string }[] = (await list.json()).items;
  const id = items.find((v) => v.title === TITLE)?.id;
  expect(id, `video "${TITLE}" not in /api/videos`).toBeTruthy();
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
      await expect(notice).toHaveCount(0);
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
    await box.uncheck();
    await page.getByLabel("Your password").fill("wrong-password");
    await page
      .getByRole("button", { name: "Keep my downloads private" })
      .click();
    await expect(page.getByText("Current password is incorrect")).toBeVisible();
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
