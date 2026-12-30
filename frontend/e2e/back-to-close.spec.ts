import { devices, type Page } from "@playwright/test";
import {
  ensureNavVisible,
  expect,
  morphDone,
  settled,
  test,
  videoCard,
} from "./fixtures";

/**
 * Back closes the topmost open dialog, sheet or panel, and leaves the page
 * only when none is open, as phones do it. However one was closed, the
 * browser's history is left as if it had never been open: one Back, one page.
 * `goBack` here is not quite the browser's button: see browser-back.spec.ts.
 */

/** Playlists, then the library: Back from the library is Playlists. */
async function openLibrary(page: Page) {
  await page.goto("/playlists");
  await expect(
    page.getByRole("heading", { name: "Playlists", level: 1 })
  ).toBeVisible();
  await page.getByRole("link", { name: "HORDE" }).click();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
}
const onPlaylists = async (page: Page) => {
  await expect(page).toHaveURL(/\/playlists$/);
  await expect(
    page.getByRole("heading", { name: "Playlists", level: 1 })
  ).toBeVisible();
};

/** Give a seeded channel its YouTube address; the suite is offline. */
async function onYoutube(page: Page, name: string) {
  const url = `https://youtube.com/@${name.toLowerCase()}`;
  await page.route(/\/api\/channels(\?.*)?$/, async (route) => {
    const response = await route.fetch();
    const rows = (await response.json()) as { channel: string }[];
    await route.fulfill({
      response,
      json: rows.map((row) =>
        row.channel === name ? { ...row, channel_url: url } : row
      ),
    });
  });
  await page.route(/\/api\/channels\/feed\?/, (route) =>
    route.fulfill({
      json: { channel: name, channel_url: url, entries: [], has_more: false },
    })
  );
  await page.route(/\/api\/live\/channel\?/, (route) =>
    route.fulfill({ json: { live: null } })
  );
}

async function askToDelete(page: Page) {
  const select = page.getByRole("button", { name: "Select", exact: true });
  if (await select.isVisible()) {
    await select.click();
    await videoCard(page, "Kiln fire").click();
  }
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

test("Back closes a question without answering it, then leaves the page", async ({
  page,
}) => {
  await openLibrary(page);
  const dialog = await askToDelete(page);
  await page.goBack();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/\/$/);
  // Still selecting, and nothing was deleted.
  await expect(page.getByText("1 selected")).toBeVisible();
  // Then select mode, then the page.
  await page.goBack();
  await expect(page.getByText("1 selected")).toHaveCount(0);
  await expect(page).toHaveURL(/\/$/);
  await expect(
    page.getByRole("button", { name: "Select", exact: true })
  ).toBeVisible();
  await page.goBack();
  await onPlaylists(page);
  await page.goForward();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
});

test("a dialog closed any other way leaves nothing behind for Back", async ({
  page,
}) => {
  await openLibrary(page);
  for (const close of [
    (d: ReturnType<Page["getByRole"]>) =>
      d.getByRole("button", { name: "Cancel" }).click(),
    () => page.keyboard.press("Escape"),
    () => page.mouse.click(5, 450),
  ]) {
    const dialog = await askToDelete(page);
    await close(dialog);
    await expect(dialog).toHaveCount(0);
    await settled(page, 1); // select mode
  }
  await page
    .getByRole("button", { name: "Cancel", exact: true })
    .last()
    .click();
  await settled(page);
  await page.goBack();
  await onPlaylists(page);
  await page.goForward();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("a reload with a dialog open leaves nothing behind for Back", async ({
  page,
}) => {
  await openLibrary(page);
  await askToDelete(page);
  await page.reload();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await settled(page);
  await page.goBack();
  await onPlaylists(page);
});

test("a dialog whose answer leaves the page is not in the way of Back", async ({
  page,
}) => {
  await openLibrary(page);
  await videoCard(page, "Kiln fire").click();
  await expect(
    page.getByRole("heading", { name: "Kiln fire", level: 1 })
  ).toBeVisible();
  await morphDone(page);
  await page.getByTitle("More actions").click();
  await page.getByRole("menuitem", { name: /^Delete/ }).click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: /trash|^Delete/ })
    .click();
  // Deleted, and home again.
  await expect(page).toHaveURL(/\/$/);
  await expect(videoCard(page, "Cedar Notes").first()).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.goBack();
  await expect(page).toHaveURL(/\/watch\/\d+$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await page.goBack();
  await onPlaylists(page);
});

test("Back goes through a sheet and the question over it one at a time", async ({
  page,
}) => {
  await onYoutube(page, "Northwind");
  await openLibrary(page);
  await page
    .getByRole("button", { name: /Northwind/ })
    .first()
    .click();
  await expect(page).toHaveURL(/\?channel=Northwind$/);
  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  const openSheet = async () => {
    await page.getByRole("button", { name: /indexed$/ }).click();
    await expect(sheet).toBeVisible();
  };
  await openSheet();
  await sheet.getByLabel("Newest videos to index").fill("100");
  await sheet.getByRole("button", { name: "Save", exact: true }).click();
  const question = page.getByRole("dialog", { name: /^Index only/ });
  await expect(question).toBeVisible();
  await page.goBack();
  await expect(question).toHaveCount(0);
  await expect(sheet).toBeVisible();
  await page.goBack();
  await expect(sheet).toHaveCount(0);
  await expect(page).toHaveURL(/\?channel=Northwind$/);

  // A link in it opens its page; Back from there is the channel, and Forward
  // the page again.
  await openSheet();
  await sheet.getByRole("link", { name: "Manage in Settings" }).click();
  const settings = page.getByRole("heading", { name: "Settings", level: 1 });
  await expect(settings).toBeVisible();
  await expect(sheet).toHaveCount(0);
  await page.goBack();
  await expect(page).toHaveURL(/\?channel=Northwind$/);
  await expect(settings).toHaveCount(0);
  await expect(sheet).toHaveCount(0);
  await page.goForward();
  await expect(settings).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(/\?channel=Northwind$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await page.goBack();
  await onPlaylists(page);
});

test("Back asks before a note or an edit is thrown away", async ({ page }) => {
  await openLibrary(page);
  await videoCard(page, "Kiln fire").click();
  await expect(page).toHaveURL(/\/watch\//);
  const open = async (item: string) => {
    await page.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitem", { name: item }).click();
  };
  const save = page.getByRole("button", { name: "Save changes" });
  const question = page.getByRole("dialog", { name: "Discard your changes?" });

  // Nothing typed: Back closes the form, and asks nothing.
  await open("Edit details");
  await expect(save).toBeVisible();
  await settled(page, 1);
  await page.goBack();
  await expect(save).toHaveCount(0);
  await expect(question).toHaveCount(0);
  await expect(page).toHaveURL(/\/watch\//);

  await open("Add note");
  const note = page.getByRole("textbox", { name: "Notes" });
  await note.fill("Reaches cone 10 at midnight");
  await note.press("Escape"); // is not for the form
  await settled(page, 1);
  await page.goBack();
  await expect(question).toBeVisible();
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(question).toHaveCount(0);
  await expect(note).toHaveValue("Reaches cone 10 at midnight");
  await expect(note).toBeFocused();
  // Again, with the answer the other way; the arrow under the video is Back.
  await settled(page, 1);
  await page.getByRole("link", { name: "Back", exact: true }).click();
  await question.getByRole("button", { name: "Discard" }).click();
  await expect(save).toHaveCount(0);
  await expect(page).toHaveURL(/\/watch\//);
  await settled(page);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
});

test("a link asks before a note is lost, and the next video waits for it", async ({
  page,
}) => {
  await openLibrary(page);
  await videoCard(page, "Kiln fire").click();
  const video = page.locator("video").first();
  await expect
    .poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState))
    .toBeGreaterThan(1);
  const end = () =>
    video.evaluate((v: HTMLVideoElement) => {
      v.pause();
      v.dispatchEvent(new Event("ended"));
    });
  const next = page.getByText(/^Playing next/);
  await end();
  await expect(next).toBeVisible();
  await page.getByRole("button", { name: "More actions" }).click();
  await page.getByRole("menuitem", { name: "Add note" }).click();
  await expect(next).toHaveCount(0);
  const note = page.getByRole("textbox", { name: "Notes" });
  await note.fill("Reaches cone 10 at midnight");
  await end();
  await expect(next).toHaveCount(0);

  const question = page.getByRole("dialog", { name: "Discard your changes?" });
  await ensureNavVisible(page);
  const home = page.getByRole("link", { name: "HORDE" });
  await home.click();
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(question).toHaveCount(0);
  await expect(page).toHaveURL(/\/watch\//);
  await expect(note).toHaveValue("Reaches cone 10 at midnight");
  await settled(page, 1);
  await home.click();
  await question.getByRole("button", { name: "Discard" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await expect(question).toHaveCount(0);
  await settled(page);
  await page.goBack();
  await expect(page).toHaveURL(/\/watch\//);
  await expect(note).toHaveCount(0);
});

test("a sheet asks before a name typed in it is thrown away", async ({
  page,
}) => {
  await page.goto("/?channel=Kiln");
  await page.getByRole("button", { name: "Channel settings" }).click();
  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  const name = sheet.getByLabel("Channel name");
  const question = page.getByRole("dialog", { name: "Discard your changes?" });
  await name.fill("Kiln and clay");
  await name.press("Escape");
  await question.getByRole("button", { name: "Keep editing" }).click();
  await expect(name).toHaveValue("Kiln and clay");
  await settled(page, 1);
  await page.goBack();
  await question.getByRole("button", { name: "Discard" }).click();
  await expect(sheet).toHaveCount(0);
});

test("a question half typed to Ask is still there when it opens again", async ({
  page,
}) => {
  await page.goto("/");
  const open = page.getByRole("button", { name: "Ask", exact: true });
  await open.click();
  const box = page.locator("[data-horde='help-chat'] textarea");
  await box.fill("Where do my");
  await box.press("Escape");
  await expect(box).toHaveCount(0);
  await open.click();
  await expect(box).toHaveValue("Where do my");
});

test("Back ends selecting in the history before it leaves", async ({
  page,
}) => {
  await openLibrary(page);
  await page.getByRole("link", { name: /^History/ }).click();
  await page.getByRole("button", { name: "Select" }).click();
  const done = page.getByRole("button", { name: "Done", exact: true });
  await expect(done).toBeVisible();
  await settled(page, 1);
  await page.goBack();
  await expect(done).toHaveCount(0);
  await expect(page).toHaveURL(/\/history$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/$/);
});

test("a sheet opened by the address closes for good", async ({ page }) => {
  await openLibrary(page);
  // As the Subscriptions page links it.
  await page.evaluate(() => {
    window.history.pushState(
      { ...window.history.state, idx: 9, key: "link" },
      "",
      "/?channel=Northwind&settings=ask"
    );
    window.location.reload();
  });
  const sheet = page.getByRole("dialog", { name: "Channel settings" });
  await expect(sheet).toBeVisible();
  await expect(page).toHaveURL(/\?channel=Northwind$/);
  // It has a history entry once the page has been touched.
  await sheet.getByRole("heading", { name: "Channel settings" }).click();
  await settled(page, 1);
  await page.goBack();
  await expect(sheet).toHaveCount(0);
  await expect(page).toHaveURL(/\?channel=Northwind$/);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: /^Northwind/, level: 1 })
  ).toBeVisible();
  await expect(sheet).toHaveCount(0);
});

/** Open the algorithm panel from a card of Recommended. */
async function openAlgorithm(page: Page) {
  await page.getByRole("tab", { name: "Recommended" }).click();
  await page
    .locator("[data-rec-key]")
    .first()
    .getByRole("button", { name: "Tune recommendations" })
    .click();
  await page.getByRole("menuitem", { name: /^Why/ }).click();
  const why = page.getByRole("dialog", { name: "Why this video?" });
  await expect(why).toBeVisible();
  await why.getByRole("button", { name: /algorithm/i }).click();
  await expect(why).toHaveCount(0);
  const panel = page.locator("[data-horde='side-panel']");
  await expect(panel).toBeVisible();
  return panel;
}

const openFirstRecommended = async (page: Page) => {
  await page.locator("[data-rec-key]").first().locator("a").first().click();
  await expect(page).toHaveURL(/\/watch/);
  await morphDone(page);
};

test("Back leaves a panel beside the page alone", async ({ page }) => {
  await openLibrary(page);
  const ask = page.locator("[data-horde='help-chat']");
  await page.getByRole("button", { name: "Ask", exact: true }).click();
  await expect(ask).toBeVisible();
  await page.getByRole("link", { name: "History", exact: true }).click();
  await expect(page).toHaveURL(/\/history$/);
  await page.goBack();
  await expect(videoCard(page, "Kiln fire")).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(/\/history$/);
  await page.goBack();
  await page.goBack();
  await onPlaylists(page);
  await expect(ask).toBeVisible();
});

test("the channel list over the page closes on Back, and with the room for it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 820, height: 1100 });
  await openLibrary(page);
  const list = page.getByRole("button", { name: "Close channels" });
  const openList = async () => {
    await page.getByRole("button", { name: "Expand channels" }).click();
    await expect(list).toBeVisible();
    await settled(page, 1);
  };
  await openList();
  await page.goBack();
  await expect(list).toBeHidden();
  await expect(page).toHaveURL(/\/$/);
  await openList();
  // Too narrow for it, as when a tablet is turned: nothing to close.
  await page.setViewportSize({ width: 600, height: 1100 });
  await expect(list).toBeHidden();
  await settled(page);
  await page.goBack();
  await onPlaylists(page);
});

test.describe("on a phone", () => {
  test.use({
    viewport: { width: 390, height: 844 },
    userAgent: devices["Pixel 7"].userAgent,
    isMobile: true,
    hasTouch: true,
  });

  test("Back closes the download sheet, the Ask sheet and the menu", async ({
    page,
  }) => {
    await openLibrary(page);
    await videoCard(page, "Kiln fire").click();
    const title = page.getByRole("heading", { name: "Kiln fire", level: 1 });
    await expect(title).toBeVisible();
    await morphDone(page);
    const url = page.url();

    await page.locator("[data-horde='download-button']").click();
    const sheet = page.getByRole("dialog", { name: "Download" });
    await expect(sheet).toBeVisible();
    await page.goBack();
    await expect(sheet).toHaveCount(0);
    await expect(page).toHaveURL(url);

    await page.getByRole("button", { name: "Ask", exact: true }).click();
    const ask = page.locator("[data-horde='help-chat']");
    await expect(ask).toBeVisible();
    await page.goBack();
    await expect(ask).toHaveCount(0);
    await expect(page).toHaveURL(url);

    const toggle = page.getByRole("button", { name: "Toggle navigation menu" });
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-expanded", "true");
    await page.goBack();
    await expect(toggle).toHaveAttribute("aria-expanded", "false");
    await expect(page).toHaveURL(url);

    // The menu's links are pages like any other.
    await toggle.click();
    await page.getByRole("link", { name: "History", exact: true }).click();
    await expect(page).toHaveURL(/\/history$/);
    await page.goBack();
    await expect(title).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(/\/$/);
    await page.goBack();
    await onPlaylists(page);
  });

  test("Back closes the panel a dialog opened, not the dialog again", async ({
    page,
  }) => {
    await openLibrary(page);
    const panel = await openAlgorithm(page);
    await page.goBack();
    await expect(panel).toHaveCount(0);
    await expect(page).toHaveURL(/\/$/);
    await page.goBack();
    await onPlaylists(page);
  });

  test("Forward still works from a page whose panel comes back with it", async ({
    page,
  }) => {
    await openLibrary(page);
    const panel = await openAlgorithm(page);
    await openFirstRecommended(page);
    await settled(page);
    const video = page.url();
    await page.goBack();
    await expect(panel).toBeVisible();
    await page.goForward();
    await expect(page).toHaveURL(video);
  });

  test("the page stays where it is under Ask, and is found there again", async ({
    page,
  }) => {
    await openLibrary(page);
    const ask = page.locator("[data-horde='help-chat']");
    const scrolled = () => page.evaluate(() => Math.round(window.scrollY));
    const openAsk = async () => {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.getByRole("button", { name: "Ask", exact: true }).click();
      await expect(ask).toBeVisible();
      // It is not modal: the page goes on scrolling over it.
      await page.evaluate(() => window.scrollTo(0, 200));
      await expect.poll(scrolled).toBe(200);
    };
    for (const close of [
      () => ask.getByRole("button", { name: "Close", exact: false }).click(),
      () => page.goBack(),
    ]) {
      await openAsk();
      await close();
      await expect(ask).toHaveCount(0);
      await settled(page);
      await page.waitForTimeout(100);
      expect(await scrolled()).toBe(200);
    }
    await openAsk();
    const card = page.locator('main a[href^="/watch/"]:visible');
    await card.first().evaluate((a: HTMLElement) => a.click());
    await expect(page).toHaveURL(/\/watch\//);
    await morphDone(page);
    await page.goBack();
    await expect(ask).toHaveCount(0);
    await page.goBack();
    await expect(videoCard(page, "Kiln fire")).toBeVisible();
    await expect.poll(scrolled).toBe(200);
    await page.goBack();
    await onPlaylists(page);
  });

  test("Back closes an open list or menu, and what was typed stays", async ({
    page,
  }) => {
    await openLibrary(page);
    await page.goto("/download");
    const link = page.getByPlaceholder(/YouTube link/);
    await link.fill("https://example.com/watch/1");
    const quality = page.getByRole("button", { name: /quality/i }).first();
    await quality.click();
    const list = page.getByRole("listbox");
    await expect(list).toBeVisible();
    await page.goBack();
    await expect(list).toHaveCount(0);
    await expect(page).toHaveURL(/\/download$/);
    await expect(link).toHaveValue("https://example.com/watch/1");

    // A question asked from a menu: Back closes the question, not the page.
    await page.goto("/");
    await videoCard(page, "Kiln fire").click();
    await page.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitem", { name: /Delete/ }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    await settled(page, 1);
    await page.goBack();
    await expect(dialog).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\//);
    await page.goBack();
    await expect(page).toHaveURL(/\/$/);
  });

  test("Back closes the search box, then leaves the page", async ({ page }) => {
    await openLibrary(page);
    const box = page.getByLabel("Search library");
    const search = page.getByRole("button", { name: "Search", exact: true });
    await search.click();
    await expect(box).toBeFocused();
    await settled(page, 1);
    await page.goBack();
    await expect(box).toHaveCount(0);
    await expect(page).toHaveURL(/\/$/);

    // With results: Back leaves the search, box and all.
    await search.click();
    await box.fill("kiln");
    await expect(page).toHaveURL("/?q=kiln");
    await settled(page);
    await page.goBack();
    await expect(page).toHaveURL(/\/$/);
    await expect(box).toHaveCount(0);
    await page.goBack();
    await onPlaylists(page);
  });

  test("Back closes a menu of the selection before the selection", async ({
    page,
  }) => {
    await openLibrary(page);
    await page.getByRole("button", { name: "Select", exact: true }).click();
    await videoCard(page, "Kiln fire").click();
    await page.getByRole("button", { name: "Add note" }).click();
    const note = page.getByRole("dialog", { name: "Note for selected videos" });
    await expect(note).toBeVisible();
    await settled(page, 2);
    await page.goBack();
    await expect(note).toHaveCount(0);
    await expect(page.getByText("1 selected")).toBeVisible();
    await page.goBack();
    await expect(page.getByText("1 selected")).toHaveCount(0);
    await expect(page).toHaveURL(/\/$/);
  });

  test("a reloaded search says what was searched for", async ({ page }) => {
    await page.goto("/?q=kiln");
    const box = page.getByLabel("Search library");
    await expect(box).toHaveValue("kiln");
    // Without the keyboard coming up over the results.
    await expect(box).not.toBeFocused();
    await videoCard(page, "Kiln fire").click();
    await expect(page).toHaveURL(/\/watch\//);
    await page.goBack();
    await expect(box).toHaveValue("kiln");
    // Put away, it stays away.
    await page.getByRole("button", { name: "Close search" }).click();
    await expect(box).toHaveCount(0);
  });
});

test.describe("on a tablet", () => {
  test.use({
    viewport: { width: 820, height: 1180 },
    hasTouch: true,
    isMobile: true,
  });

  test("Back closes an open list or menu there too", async ({ page }) => {
    await openLibrary(page);
    await page.getByRole("button", { name: "Sort" }).first().tap();
    const list = page.getByRole("listbox");
    await expect(list).toBeVisible();
    await page.goBack();
    await expect(list).toHaveCount(0);
    await expect(page).toHaveURL(/\/$/);

    await videoCard(page, "Kiln fire").tap();
    await page.getByRole("button", { name: "More actions" }).tap();
    const menu = page.getByRole("menu", { name: "Video actions" });
    await expect(menu).toBeVisible();
    await page.goBack();
    await expect(menu).toHaveCount(0);
    await expect(page).toHaveURL(/\/watch\//);
    await page.goBack();
    await expect(page).toHaveURL(/\/$/);
  });

  test("a finger moves the mini player", async ({ page }) => {
    await page.goto("/");
    await videoCard(page, "Aurora Drift").first().tap();
    await expect(page).toHaveURL(/\/watch\//);
    const video = page.locator("video").first();
    await video.evaluate((v: HTMLVideoElement) => {
      v.muted = true;
      v.loop = true;
      return v.play();
    });
    await page.goBack();
    const mini = page.locator(".player-mini");
    await expect(mini).toBeVisible();
    // Its way to the corner is over.
    let box = (await mini.boundingBox())!;
    await expect
      .poll(async () => {
        const before = box;
        box = (await mini.boundingBox())!;
        return box.y === before.y && box.x === before.x;
      })
      .toBe(true);
    const x = box.x + box.width / 2;
    const y = box.y + box.height / 2;
    const cdp = await page.context().newCDPSession(page);
    const touch = (type: string, dy?: number) =>
      cdp.send("Input.dispatchTouchEvent", {
        type: type as "touchStart",
        touchPoints: dy === undefined ? [] : [{ x, y: y - dy }],
      });
    await touch("touchStart", 0);
    for (let dy = 20; dy <= 300; dy += 20) await touch("touchMove", dy);
    await touch("touchEnd");
    await expect
      .poll(async () => box.y - (await mini.boundingBox())!.y)
      .toBeGreaterThan(250);
  });
});
