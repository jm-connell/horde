import type { Locator } from "@playwright/test";
import {
  contextAs,
  CSRF_HEADERS,
  expect,
  settled,
  test,
  videoCard,
} from "./fixtures";

test("adding a video leaves the focus in the search box for the next", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByPlaceholder("Playlist name").fill("One after another");
  await page.getByRole("button", { name: "Create" }).click();
  await page.getByRole("button", { name: "Add video", exact: true }).click();
  const box = page.getByRole("combobox", {
    name: "Search library or paste a download link",
  });
  await expect(box).toBeFocused();

  // With the keyboard, typing on without looking.
  await page.keyboard.type("Kiln fire");
  await expect(page.getByRole("option", { name: /Kiln fire/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("link", { name: /Kiln fire/ })).toBeVisible();
  await expect(box).toHaveValue("");
  await expect(box).toBeFocused();

  // And with the mouse.
  await page.keyboard.type("Cedar Notes");
  await page.getByRole("option", { name: /Cedar Notes/ }).click();
  await expect(page.getByRole("link", { name: /Cedar Notes/ })).toBeVisible();
  await expect(box).toHaveValue("");
  await expect(box).toBeFocused();
});

test("a playlist is built, reordered, trimmed and deleted", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByPlaceholder("Playlist name").fill("Weekend mix");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(
    page.getByRole("heading", { name: "Weekend mix", level: 3 })
  ).toBeVisible();

  // Everything below happens inside the open playlist's panel.
  const panelId = await page
    .getByRole("button", { name: "Collapse playlist" })
    .getAttribute("aria-controls");
  const panel = page.locator(`#${panelId}`);
  const header = page.locator(`#${panelId!.replace("panel", "row")}`);
  await expect(panel.getByText("No videos yet.")).toBeVisible();

  // Add two library videos from the playlist's own search box.
  for (const title of ["Kiln fire", "Cedar Notes"]) {
    // The search box stays open after an add, ready for the next video.
    const opener = panel.getByRole("button", {
      name: "Add video",
      exact: true,
    });
    if ((await opener.getAttribute("aria-expanded")) === "false") {
      await opener.click();
    }
    await panel
      .getByRole("combobox", {
        name: "Search library or paste a download link",
      })
      .fill(title);
    await panel.getByRole("option", { name: new RegExp(title) }).click();
    await expect(
      panel.getByRole("link", { name: new RegExp(title) })
    ).toBeVisible();
  }
  const rows = panel.getByRole("link", { name: /Kiln fire|Cedar Notes/ });
  await expect(rows).toHaveText([/Kiln fire/, /Cedar Notes/]);
  await expect(header.getByText("2 videos")).toBeVisible();

  // Drag the second video above the first; the order survives a reload.
  const handles = panel.getByRole("button", { name: "Drag to reorder videos" });
  // Synthetic HTML5 drag events: a real mouse drag depends on frame timing, and
  // under load the drop was sometimes released before dragover had run.
  const transfer = await page.evaluateHandle(() => new DataTransfer());
  await handles.nth(1).dispatchEvent("dragstart", { dataTransfer: transfer });
  await rows.first().dispatchEvent("dragover", {
    dataTransfer: transfer,
  });
  await rows.first().dispatchEvent("drop", {
    dataTransfer: transfer,
  });
  await handles.nth(1).dispatchEvent("dragend", { dataTransfer: transfer });
  await expect(rows).toHaveText([/Cedar Notes/, /Kiln fire/]);
  // The reload keeps this playlist open (?open=<id>).
  await page.reload();
  await expect(rows).toHaveText([/Cedar Notes/, /Kiln fire/]);

  // Remove one.
  await panel.getByTitle("Remove from playlist").first().click();
  await expect(rows).toHaveText([/Kiln fire/]);
  await expect(header.getByText("1 video", { exact: true })).toBeVisible();

  // Deleting asks first; cancelling keeps the playlist.
  await panel.getByRole("button", { name: "Delete", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Delete this playlist?" });
  await expect(dialog).toContainText("Videos stay in your library.");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Weekend mix", level: 3 })
  ).toBeVisible();

  await panel.getByRole("button", { name: "Delete", exact: true }).click();
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(
    page.getByRole("heading", { name: "Weekend mix", level: 3 })
  ).toHaveCount(0);
  await settled(page);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Evening set", level: 3 })
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Weekend mix", level: 3 })
  ).toHaveCount(0);

  // The videos themselves are untouched.
  await page.goto("/");
  await expect(
    page.locator("[data-horde='video-card']", { hasText: "Kiln fire" })
  ).toBeVisible();
});

test("playlists can be renamed from the row", async ({ page }) => {
  await page.goto("/playlists");
  await page
    .locator("[id^='playlist-row-']")
    .filter({ has: page.getByRole("heading", { name: "Evening set" }) })
    .getByRole("button", { name: "Edit playlist" })
    .click();
  const name = page.getByLabel("Playlist name");
  await name.fill("Night set");
  await name.press("Enter");
  await expect(
    page.getByRole("heading", { name: "Night set", level: 3 })
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole("heading", { name: "Night set", level: 3 })
  ).toBeVisible();
});

test("a private playlist is seen and edited only by its owner", async ({
  page,
  browser,
  baseURL,
}) => {
  // The administrator makes one private playlist; the shared seed stays App-wide.
  await page.goto("/playlists");
  // The radio itself is visually hidden; the segmented control is its label.
  await page
    .locator("label")
    .filter({ hasText: /^Private$/ })
    .click();
  await expect(page.getByRole("radio", { name: "Private" })).toBeChecked();
  await page.getByPlaceholder("Playlist name").fill("Secret mix");
  await page.getByRole("button", { name: "Create" }).click();
  const secret = page.getByRole("heading", { name: "Secret mix", level: 3 });
  await expect(secret).toBeVisible();
  const secretRow = page
    .locator("[id^='playlist-row-']")
    .filter({ has: secret });
  await expect(secretRow.getByText("Private", { exact: true })).toBeVisible();
  const secretId = Number(
    (await secretRow.getAttribute("id"))!.replace("playlist-row-", "")
  );
  // Another account sees the shared playlist, "by admin", and nothing of the private one.
  const memberCtx = await contextAs(browser, baseURL, "member");
  const member = await memberCtx.newPage();
  await member.goto("/playlists");
  const evening = member
    .locator("[id^='playlist-row-']")
    .filter({ has: member.getByRole("heading", { name: "Evening set" }) });
  await expect(evening).toContainText("by admin");
  await expect(member.getByText("Secret mix")).toHaveCount(0);
  const hidden = await memberCtx.request.get(`/api/playlists/${secretId}`);
  expect(hidden.status()).toBe(404);
  const refused = await memberCtx.request.post(
    `/api/playlists/${secretId}/items`,
    { headers: CSRF_HEADERS, data: { video_id: 1 } }
  );
  expect(refused.status()).toBe(404);
  await memberCtx.close();

  // A viewer (no Manage playlists) may make a private playlist only, and can
  // look at, but not change, the shared one.
  const viewerCtx = await contextAs(browser, baseURL, "viewer");
  const viewer = await viewerCtx.newPage();
  await viewer.goto("/playlists");
  await expect(viewer.getByRole("radio", { name: "App-wide" })).toBeDisabled();
  await viewer.getByPlaceholder("Playlist name").fill("Viewer's own");
  await viewer.getByRole("button", { name: "Create" }).click();
  await expect(
    viewer.getByRole("heading", { name: "Viewer's own", level: 3 })
  ).toBeVisible();
  // Your own and the shared playlists are listed apart.
  await expect(
    viewer.getByRole("heading", { name: "Your playlists", level: 2 })
  ).toBeVisible();
  await expect(
    viewer.getByRole("heading", { name: "Shared with everyone", level: 2 })
  ).toBeVisible();
  const sharedRow = viewer
    .locator("[id^='playlist-row-']")
    .filter({ has: viewer.getByRole("heading", { name: "Evening set" }) });
  await sharedRow.getByRole("button", { name: "Expand playlist" }).click();
  await expect(
    viewer.getByRole("link", { name: /Aurora Drift/ })
  ).toBeVisible();
  await expect(sharedRow.getByRole("button", { name: "Delete" })).toHaveCount(
    0
  );
  await expect(sharedRow.getByTitle("Remove from playlist")).toHaveCount(0);
  await expect(
    sharedRow.getByRole("button", { name: "Edit playlist" })
  ).toHaveCount(0);
  await viewerCtx.close();

  // The administrator never sees the viewer's private playlist.
  await page.reload();
  await expect(page.getByText("Viewer's own")).toHaveCount(0);
});

test("the + Playlist menu says who sees a playlist made in it", async ({
  page,
}) => {
  let mayShare = true;
  await page.route("**/api/auth/state", async (route) => {
    const response = await route.fetch();
    const state = await response.json();
    if (!mayShare)
      Object.assign(state.user, { is_admin: false, permissions: [] });
    await route.fulfill({ response, json: state });
  });
  const newName = page.getByPlaceholder("New playlist", { exact: true });
  await page.goto("/");
  await videoCard(page, "Kiln fire").click();
  await page.getByRole("button", { name: "+ Playlist" }).click();
  await expect(newName).toHaveAccessibleDescription(
    "A new playlist is App-wide: everyone can see it. You can change that under Playlists."
  );

  // Without the permission to share, it is private.
  mayShare = false;
  await page.reload();
  await page.getByRole("button", { name: "+ Playlist" }).click();
  await expect(newName).toHaveAccessibleDescription(
    "A new playlist is private: only you can see it."
  );
});

test("a playlist mixes downloaded and streamed videos and can leave the server", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByRole("heading", { name: "Watch later", level: 3 }).click();
  const panelId = await page
    .getByRole("button", { name: "Collapse playlist" })
    .getAttribute("aria-controls");
  const panel = page.locator(`#${panelId}`);
  const header = page.locator(`#${panelId!.replace("panel", "row")}`);
  const entries = panel.locator("[data-horde='playlist-entry']");

  await expect(entries).toHaveCount(2);
  await expect(header.getByText("2 videos · 1 downloaded")).toBeVisible();
  const streamed = entries.filter({ hasText: "Ridge walk" });
  await expect(
    streamed.getByRole("button", { name: "Download", exact: true })
  ).toBeVisible();
  // A streamed entry opens as a stream.
  await expect(streamed.getByRole("link")).toHaveAttribute(
    "href",
    /\/watch\?url=.*e2estream01/
  );
  await expect(
    panel.getByRole("button", { name: "Download all (1)" })
  ).toBeVisible();

  // Removing it from the server keeps it in the playlist, as a stream.
  await panel.getByRole("button", { name: "Remove from server" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Remove these videos from the server?",
  });
  await expect(dialog).toContainText("1 video");
  await dialog.getByRole("button", { name: "Remove from server" }).click();
  await expect(header.getByText("2 videos · 0 downloaded")).toBeVisible();
  await expect(
    entries
      .filter({ hasText: "Cedar Notes" })
      .getByRole("button", { name: "Download", exact: true })
  ).toBeVisible();
  await expect(
    panel.getByRole("button", { name: "Download all (2)" })
  ).toBeVisible();
  await expect(
    panel.getByRole("button", { name: "Remove from server" })
  ).toHaveCount(0);
});

test("the buttons of an open playlist never lie on top of each other", async ({
  page,
}) => {
  await page.goto("/playlists");
  await page.getByRole("heading", { name: "Watch later", level: 3 }).click();
  const panel = page.getByRole("region");
  // With only downloaded videos left there is no "Download all", and the
  // buttons after it fit beside "Add video" on a phone, or nearly.
  await panel
    .locator("[data-horde='playlist-entry']", { hasText: "Ridge walk" })
    .getByTitle("Remove from playlist")
    .click();
  await expect(
    panel.getByRole("button", { name: /^Download all/ })
  ).toHaveCount(0);
  const add = panel.getByRole("button", { name: "Add video", exact: true });
  const search = panel.getByRole("combobox");
  const controls = ["Play all", "Remove from server", "Delete"].map((name) =>
    panel.getByRole("button", { name, exact: true })
  );
  await expect(controls[1]).toBeVisible();
  /** Pairs that share a spot, by place in the list. */
  const overlaps = async (all: Locator[]) => {
    const boxes = await Promise.all(
      all.map(async (control) => (await control.boundingBox())!)
    );
    return boxes.flatMap((a, i) =>
      boxes.flatMap((b, j) =>
        i < j &&
        a.x < b.x + b.width &&
        b.x < a.x + a.width &&
        a.y < b.y + b.height &&
        b.y < a.y + a.height
          ? [`${i} and ${j}`]
          : []
      )
    );
  };
  // Phones upright and on their side.
  for (const width of [390, 440, 844]) {
    await page.setViewportSize({ width, height: 844 });
    await expect.poll(() => overlaps([add, ...controls])).toEqual([]);
    await add.click();
    await expect(search).toBeFocused();
    await expect.poll(() => overlaps([search, ...controls])).toEqual([]);
    // Room to read what is typed.
    await expect
      .poll(async () => (await search.boundingBox())!.width)
      .toBeGreaterThan(150);
    await panel.getByRole("button", { name: "Close add video" }).click();
  }
});

test("a video's title in an open playlist can be read on a phone", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/playlists");
  await page.getByRole("heading", { name: "Watch later", level: 3 }).click();
  const entries = page.locator("[data-horde='playlist-entry']");
  // One that is not downloaded has the most buttons.
  await expect(
    entries
      .filter({ hasText: "Ridge walk" })
      .getByRole("button", { name: "Download", exact: true })
  ).toBeVisible();
  // As it is, and with the largest interface and text size (applyToDom.ts).
  for (const scale of [1, 1.25]) {
    await page.evaluate((by) => {
      const root = document.documentElement.style;
      root.fontSize = `${16 * by}px`;
      root.setProperty("--ui-text-scale", String(by));
    }, scale);
    for (const title of ["Ridge walk", "Cedar Notes"])
      await expect
        .poll(
          () =>
            entries
              .getByText(title, { exact: true })
              .evaluate(
                (el) =>
                  el.scrollWidth <= el.clientWidth &&
                  el.scrollHeight <= el.clientHeight
              ),
          { message: `"${title}" at ${scale}` }
        )
        .toBe(true);
    // Nothing sticks out to the side to make room for it.
    for (const button of await entries.getByRole("button").all()) {
      const box = (await button.boundingBox())!;
      expect(box.x + box.width).toBeLessThanOrEqual(390);
    }
  }
});

test("the arrow keys move a playlist's video, and the order is saved", async ({
  page,
}) => {
  const titles = ["Kiln fire", "Cedar Notes", "Aurora"];
  const created = await page.request.post("/api/playlists", {
    headers: CSRF_HEADERS,
    data: { name: "By keyboard" },
  });
  const { id } = (await created.json()) as { id: number };
  for (const title of titles) {
    const found = await page.request.get(
      `/api/videos?q=${encodeURIComponent(title)}`
    );
    const { items } = (await found.json()) as {
      items: { id: number; title: string }[];
    };
    const video = items.find((v) => v.title.includes(title))!;
    const added = await page.request.post(`/api/playlists/${id}/items`, {
      headers: CSRF_HEADERS,
      data: { video_id: video.id },
    });
    expect(added.ok()).toBeTruthy();
  }
  // A slow server: an answer comes back after the next keys were pressed.
  await page.route(/\/api\/playlists\/\d+\/reorder$/, async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    await route.continue();
  });
  await page.goto(`/playlists?open=${id}`);
  const entries = page.locator("[data-horde='playlist-entry']");
  const [kiln, cedar, aurora] = titles.map((title) => new RegExp(title));
  await expect(entries).toHaveText([kiln, cedar, aurora]);

  const handleOf = (title: RegExp) =>
    entries
      .filter({ hasText: title })
      .getByRole("button", { name: "Drag to reorder videos" });
  const said = page.getByRole("status").filter({ hasText: "is now" });
  const saves: string[] = [];
  page.on("requestfinished", (request) => {
    if (request.url().endsWith("/reorder")) saves.push(request.url());
  });
  await handleOf(kiln).focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(entries).toHaveText([cedar, aurora, kiln]);
  await expect(handleOf(kiln)).toBeFocused();
  await expect(said).toHaveText(/Kiln fire.* is now 3 of 3/);
  // It is the last one already.
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowUp");
  await expect(entries).toHaveText([cedar, kiln, aurora]);
  await expect(handleOf(kiln)).toBeFocused();
  await expect(said).toHaveText(/Kiln fire.* is now 2 of 3/);

  await expect.poll(() => saves.length).toBe(3);
  await expect(entries).toHaveText([cedar, kiln, aurora]);
  await page.reload();
  await expect(entries).toHaveText([cedar, kiln, aurora]);
});

test("the arrow keys move a playlist in the list, and the order is saved", async ({
  page,
}) => {
  const rows = page.locator("[id^='playlist-row-']");
  await page.goto("/playlists");
  await expect(rows).toHaveText([/Evening set/, /Watch later/]);
  for (const name of ["Third", "Fourth"]) {
    const created = await page.request.post("/api/playlists", {
      headers: CSRF_HEADERS,
      data: { name },
    });
    expect(created.ok()).toBeTruthy();
  }
  // A slow server: an answer comes back after the next keys were pressed.
  const saves: number[] = [];
  await page.route("**/api/playlists/reorder", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 300));
    const response = await route.fetch();
    saves.push(response.status());
    await route.fulfill({ response });
  });
  await page.reload();
  // The newest comes first.
  await expect(rows).toHaveText([
    /Fourth/,
    /Third/,
    /Evening set/,
    /Watch later/,
  ]);
  const handle = rows
    .filter({ hasText: "Fourth" })
    .getByRole("button", { name: "Drag to reorder playlists" });
  const said = page.getByRole("status").filter({ hasText: "is now" });
  await handle.focus();
  // Already the first one.
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowUp");
  const order = [/Third/, /Evening set/, /Fourth/, /Watch later/];
  await expect(rows).toHaveText(order);
  await expect(handle).toBeFocused();
  await expect(said).toHaveText("Fourth is now 3 of 4");

  await expect.poll(() => saves).toEqual([200, 200, 200, 200]);
  await page.reload();
  await expect(rows).toHaveText(order);
});
