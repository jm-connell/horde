import type { APIRequestContext } from "@playwright/test";
import { contextAs, CSRF_HEADERS, expect, test, videoCard } from "./fixtures";

interface Account {
  id: number;
  username: string;
}

async function memberId(admin: APIRequestContext): Promise<number> {
  const users: Account[] = await (await admin.get("/api/users")).json();
  return users.find((u) => u.username === "member")!.id;
}

async function setMemberPermissions(
  admin: APIRequestContext,
  permissions: string[]
): Promise<void> {
  const resp = await admin.patch(`/api/users/${await memberId(admin)}`, {
    headers: CSRF_HEADERS,
    data: { is_admin: false, permissions },
  });
  expect(resp.ok()).toBeTruthy();
}

test("the admin turns permissions off and the member's screens follow after a reload", async ({
  page,
  browser,
  baseURL,
}) => {
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto("/playlists");
  await expect(member.getByPlaceholder("Playlist name")).toBeVisible();
  await expect(member.getByRole("link", { name: /^Download\b/ })).toBeVisible();

  // The admin edits the member's account type in Account settings.
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member", exact: true }).click();
  for (const label of [
    "Manage playlists",
    "Edit details",
    "Download and import",
  ]) {
    const box = page
      .getByRole("region", { name: "Users" })
      .getByRole("checkbox", { name: new RegExp(`^${label}`) });
    await expect(box).toBeChecked();
    await box.uncheck();
  }
  await page.getByRole("button", { name: "Save account type" }).click();
  await expect(page.getByText("Saved member")).toBeVisible();

  // Nothing changes under the member's feet until the page loads again.
  await member.reload();
  await expect(
    member.getByRole("heading", { name: "Playlists", level: 1 })
  ).toBeVisible();
  // Private playlists need no grant; sharing one with everyone does.
  await expect(member.getByPlaceholder("Playlist name")).toBeVisible();
  await expect(member.getByRole("radio", { name: "App-wide" })).toBeDisabled();
  await expect(member.getByRole("radio", { name: "Private" })).toBeChecked();
  await expect(member.getByRole("link", { name: /^Download\b/ })).toHaveCount(
    0
  );

  await member.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(
    member.getByRole("link", { name: /Aurora Drift/ })
  ).toBeVisible();
  await expect(member.getByRole("button", { name: "Delete" })).toHaveCount(0);

  await member.goto("/");
  await videoCard(member, "Kiln fire").click();
  await member.getByTitle("More actions").click();
  await expect(
    member.getByRole("menuitemcheckbox", { name: /Autoplay related/ })
  ).toBeVisible();
  await expect(member.getByRole("menuitem", { name: "Add note" })).toHaveCount(
    0
  );
  await expect(
    member.getByRole("menuitem", { name: "Edit details" })
  ).toHaveCount(0);

  // The server enforces the same rules, with a sentence a person can act on.
  const refused = await ctx.request.post("/api/playlists", {
    headers: CSRF_HEADERS,
    data: { name: "Sneaky", visibility: "public" },
  });
  expect(refused.status()).toBe(403);
  const body = await refused.json();
  expect(body.code).toBe("permission_denied");
  expect(body.detail).toContain("Manage playlists");
  await ctx.close();
});

test("a member whose permission was revoked mid-session sees the server's reason", async ({
  page,
  request,
  browser,
  baseURL,
}) => {
  void page;
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto("/playlists");
  await member.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(
    member.getByRole("link", { name: /Harbor Lights/ })
  ).toBeVisible();

  await setMemberPermissions(request, ["download", "edit_metadata"]);

  // The open page still offers the action; the refusal arrives as a toast.
  await member.getByTitle("Remove from playlist").first().click();
  await expect(
    member.getByText(
      /Could not remove video: Your account is not allowed to do this \(Manage playlists\)/
    )
  ).toBeVisible();
  // Nothing was removed.
  await member.reload();
  await member.getByRole("heading", { name: "Evening set", level: 3 }).click();
  await expect(
    member.getByRole("link", { name: /Aurora Drift/ })
  ).toBeVisible();
  await expect(
    member.getByRole("link", { name: /Harbor Lights/ })
  ).toBeVisible();
  await ctx.close();
});

test("a member without the download right watches a stream without an error", async ({
  request,
  browser,
  baseURL,
}) => {
  await setMemberPermissions(request, []);
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  const refused: string[] = [];
  member.on("response", (r) => {
    if (r.status() === 403) refused.push(r.url());
  });
  await member.route(/\/api\/preview\/meta\?/, (route) =>
    route.fulfill({
      json: {
        id: "memberstrm1",
        title: "A stream for everyone",
        channel: "Northwind",
        channel_url: null,
        description: "",
        duration: 600,
        thumbnail_url: null,
        source_url: "https://www.youtube.com/watch?v=memberstrm1",
        library_video_id: null,
        subtitles: [],
        available_presets: ["720p"],
        view_count: 1,
        published_at: null,
      },
    })
  );
  // Asked for once the stream has started, like the download sizes.
  const started = member.waitForRequest(/\/api\/(preview\/related|comments)/);
  await member.goto(
    `/watch?url=${encodeURIComponent("https://www.youtube.com/watch?v=memberstrm1")}`
  );
  await expect(
    member.getByRole("heading", { name: "A stream for everyone", level: 1 })
  ).toBeVisible();
  await started;
  await member.waitForTimeout(500);
  expect(refused).toEqual([]);
  await ctx.close();
});
