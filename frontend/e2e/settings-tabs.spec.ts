import { contextAs, expect, test } from "./fixtures";

test("the tab bar moves with the arrow keys and keeps the chosen tab", async ({
  page,
}) => {
  await page.goto("/settings?tab=appearance");
  const tabs = page.getByRole("tablist", { name: "Settings sections" });
  await expect(tabs.getByRole("tab")).toHaveText([
    "Appearance",
    "Library",
    "Playback",
    "AI",
    "System",
  ]);
  await tabs.getByRole("tab", { name: "Appearance" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(tabs.getByRole("tab", { name: "Library" })).toHaveAttribute(
    "aria-selected",
    "true"
  );
  await expect(page.getByText("Forget video progress after")).toBeVisible();
  await page.keyboard.press("End");
  await expect(tabs.getByRole("tab", { name: "System" })).toBeFocused();
  await expect(page.getByRole("tabpanel")).toHaveAttribute(
    "aria-labelledby",
    "settings-tab-system"
  );

  // The last tab is remembered when Settings is opened without a deep link.
  await page.goto("/settings");
  await expect(tabs.getByRole("tab", { name: "System" })).toHaveAttribute(
    "aria-selected",
    "true"
  );
});

test("a deep link opens the AI jobs pane and a search jumps to another tab", async ({
  page,
}) => {
  await page.goto("/settings?tab=ai&pane=jobs");
  await expect(page.getByRole("heading", { name: "Run now" })).toBeVisible();
  await page.getByLabel("Search settings").fill("progress expiry");
  await expect(page.getByRole("tab", { name: "Library" })).toHaveAttribute(
    "aria-selected",
    "true"
  );
  await expect(
    page.getByRole("heading", { name: "Forget video progress after" })
  ).toBeVisible();
});

test("what is under Advanced opens for a search and for a link", async ({
  page,
}) => {
  const lists = page.getByLabel(/^Max listed videos per channel/);
  await page.goto("/settings?tab=library");
  const advanced = page.getByRole("button", { name: "Advanced" });
  await expect(advanced).toHaveAttribute("aria-expanded", "false");
  await page.getByLabel("Search settings").fill("channel catalog");
  await expect(advanced).toHaveAttribute("aria-expanded", "true");
  await expect(lists).toBeInViewport();

  await page.goto("/settings?tab=library&find=video-lists");
  await expect(advanced).toHaveAttribute("aria-expanded", "true");
  await expect(lists).toBeInViewport();
  await advanced.click();
  await expect(advanced).toHaveAttribute("aria-expanded", "false");
});

test("the settings search never leaves the panel blank", async ({ page }) => {
  await page.goto("/settings?tab=appearance");
  const search = page.getByLabel("Search settings");
  const panel = page.getByRole("tabpanel");
  for (const [word, heading] of [
    ["backup", "Backup"],
    ["hotkeys", "Hotkeys"],
    ["two-step", "Security"],
    ["quality", "Downloads"],
    ["stream quality", "Watch page"],
    ["top bar", "Top bar"],
  ]) {
    await search.fill(word);
    await expect(
      panel.getByRole("heading", { name: heading, exact: true })
    ).toBeVisible();
    await expect(panel.getByText("No settings match")).toHaveCount(0);
  }
  await search.fill("xyzzy");
  await expect(panel.getByText('No settings match "xyzzy".')).toBeVisible();
  await search.fill("");
  await expect(panel.getByText("No settings match")).toHaveCount(0);
});

test("a setting is found by its name, whichever tab is open", async ({
  page,
}) => {
  const search = page.getByLabel("Search settings");
  const panel = page.getByRole("tabpanel");
  for (const tab of ["appearance", "library", "playback", "system"]) {
    await page.goto(`/settings?tab=${tab}`);
    for (const [words, name] of [
      ["show live chat", "Show live chat"],
      ["show live streams", "Show live streams"],
      ["po token", "PO token provider"],
      ["bot check", "PO token provider"],
    ]) {
      await search.fill(words);
      await expect(
        panel.getByText(name, { exact: true }),
        `"${words}" from ${tab}`
      ).toBeVisible();
    }
  }
  // Still on System, which has the notification about live channels.
  await search.fill("live");
  await expect(
    panel.getByRole("heading", { name: "Notifications" })
  ).toBeVisible();
});

test("the settings search leads to what is on the Account page", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/settings?tab=appearance");
  const search = page.getByLabel("Search settings");
  const panel = page.getByRole("tabpanel");
  const anchors = new Set<string>();
  for (const [word, name] of [
    ["invite", "Invite links"],
    ["members", "Users"],
    ["parental", "Parental controls: edit a member under Users"],
    ["password", "Change password"],
    ["two-step", "Two-factor authentication"],
    ["signed-in devices", "Signed-in devices"],
    ["profile picture", "Profile"],
    ["shared device", "Downloads on shared devices"],
    ["algorithm", "Recommendation algorithm"],
    ["not interested", "Hidden from recommendations"],
  ]) {
    await search.fill(word);
    const link = panel.getByRole("link", { name, exact: true });
    await expect(link, word).toBeVisible();
    await expect(panel.getByText("No settings match")).toHaveCount(0);
    const href = (await link.getAttribute("href")) ?? "";
    anchors.add(new URLSearchParams(href.split("?")[1]).get("find") ?? "");
  }
  // Nothing of it without a search.
  await search.fill("");
  await expect(panel.getByRole("link", { name: "Invite links" })).toHaveCount(
    0
  );

  await search.fill("invite");
  await panel.getByRole("link", { name: "Invite links" }).click();
  await expect(page).toHaveURL(/\/account$/);
  const invites = page.getByRole("region", { name: "Invite links" });
  await expect(invites).toBeFocused();
  await expect(invites).toBeInViewport();
  // Every one of the links has its section there.
  for (const anchor of anchors)
    await expect(page.locator(`[data-setting="${anchor}"]`)).toHaveCount(1);

  // A member is not led to what only an administrator has.
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto("/settings");
  await member.getByLabel("Search settings").fill("invite");
  await expect(member.getByText('No settings match "invite".')).toBeVisible();
  await member.getByLabel("Search settings").fill("password");
  await expect(
    member.getByRole("link", { name: "Change password" })
  ).toBeVisible();
  await ctx.close();
});

test("a theme saved on the appearance tab can be applied and deleted", async ({
  page,
}) => {
  await page.goto("/settings?tab=appearance");
  // Saving a theme is offered only for the Custom palette.
  await expect(page.getByLabel("Theme name")).toHaveCount(0);
  await page.getByRole("button", { name: "Theme" }).click();
  const listbox = page.getByRole("listbox");
  await expect(listbox.getByText("Dark", { exact: true })).toBeVisible();
  await expect(listbox.getByText("Light", { exact: true })).toBeVisible();
  await listbox.getByRole("option", { name: "Custom", exact: true }).click();
  await page.getByLabel("Theme name").fill("Evening");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved theme “Evening”")).toBeVisible();
  await expect(page.getByLabel("Theme name")).toHaveValue("");
  const row = page.getByRole("listitem").filter({ hasText: "Evening" });
  await row.getByRole("button", { name: "Apply" }).click();
  await expect(page.getByText("Applied “Evening”")).toBeVisible();
  await row.getByRole("button", { name: "Delete" }).click();
  await expect(row).toHaveCount(0);
});

test("a pasted server address or API key is recognised and saved", async ({
  page,
}) => {
  await page.goto("/settings?tab=ai");
  const field = page.getByLabel("AI provider URL or API key");
  const savedAi = async () => {
    const saved = page.waitForResponse(
      (r) =>
        r.url().endsWith("/api/settings") && r.request().method() === "PATCH"
    );
    await page.getByRole("button", { name: "Save without testing" }).click();
    return (
      (await (await saved).json()) as {
        ai: {
          base_url: string;
          api_key_set: boolean;
          chat_model: string;
          embed_model: string;
        };
      }
    ).ai;
  };

  // A bare address on Ollama's port: http:// and /v1 are added, and Ollama's
  // starting models are suggested while none are set.
  await field.fill("host.docker.internal:11434");
  let ai = await savedAi();
  expect(ai.base_url).toBe("http://host.docker.internal:11434/v1");
  expect(ai.chat_model).toBe("llama3.2:3b");
  expect(ai.embed_model).toBe("nomic-embed-text");

  // A key with a known prefix stands for its provider; no URL or key field.
  await field.fill("sk-or-e2e-placeholder");
  await expect(page.getByText("OpenRouter key")).toBeVisible();
  await expect(page.getByLabel("AI provider API key")).toHaveCount(0);
  ai = await savedAi();
  expect(ai.base_url).toBe("https://openrouter.ai/api/v1");
  expect(ai.api_key_set).toBe(true);
  await expect(field).toHaveValue("https://openrouter.ai/api/v1");

  // Embeddings can move to a second server.
  await page.getByText("Use a different server for embeddings").click();
  await expect(page.getByLabel("Embeddings provider URL")).toBeVisible();
});

test("typing a model name keeps the list button below the box", async ({
  page,
}) => {
  await page.route("**/api/ai/test", (route) =>
    route.fulfill({
      json: {
        ok: true,
        models: [
          { id: "llama3.2:3b", name: "llama3.2:3b" },
          { id: "qwen3:8b", name: "qwen3:8b" },
        ],
      },
    })
  );
  await page.goto("/settings?tab=ai");
  await page
    .getByLabel("AI provider URL or API key")
    .fill("host.docker.internal:11434");
  await page.getByRole("button", { name: "Save without testing" }).click();

  // Every model field lists the models; switch the background one to a box.
  const typeButtons = page.getByRole("button", { name: "Type a model name" });
  await expect(typeButtons).toHaveCount(3);
  await typeButtons.nth(1).click();
  const box = page.getByRole("textbox", { name: "Background model" });
  await expect(box).toBeVisible();
  const pick = page.getByRole("button", { name: "Pick from the list" });
  const boxRect = await box.boundingBox();
  const pickRect = await pick.boundingBox();
  expect(boxRect).not.toBeNull();
  expect(pickRect).not.toBeNull();
  // On its own line under the box, not jammed against its right edge.
  expect(pickRect!.y).toBeGreaterThanOrEqual(boxRect!.y + boxRect!.height);
});

test("a closed settings tab stops polling its status", async ({ page }) => {
  let polls = 0;
  page.on("request", (r) => {
    if (new URL(r.url()).pathname === "/api/ai/status") polls += 1;
  });
  await page.goto("/settings?tab=ai");
  // The AI tab polls every 5 s while it is open.
  await expect.poll(() => polls, { timeout: 15_000 }).toBeGreaterThan(1);
  await page.getByRole("tab", { name: "Library" }).click();
  await expect(page.getByText("Forget video progress after")).toBeVisible();
  const after = polls;
  await page.waitForTimeout(7_000);
  expect(polls).toBe(after);
});
