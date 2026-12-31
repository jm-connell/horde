import type { Page, Route } from "@playwright/test";
import { contextAs, CSRF_HEADERS, expect, test } from "./fixtures";

/** Settings -> AI -> Compare models over the seeded test set and runs
 * (backend/app/e2e_seed.py `_seed_model_tests`). */

const PANE = "/settings?tab=ai&pane=tests";
const FIRST = "deepseek/deepseek-v4.1-flash";
const SECOND = "z-ai/glm-5.3-flash";

/** The pane in Advanced, which lists every run. */
async function openPane(page: Page) {
  await page.goto(PANE);
  await page.getByRole("switch", { name: "Advanced" }).click();
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
}

/** AI on with OpenRouter, so the pane can start tests. */
async function openRouter(page: Page) {
  const saved = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: {
      ai: {
        enabled: true,
        base_url: "https://openrouter.ai/api/v1",
        api_key: "sk-or-e2e",
        chat_model: FIRST,
        embed_model: "openai/text-embedding-3-small",
      },
    },
  });
  expect(saved.ok()).toBe(true);
}

/** e2e has no provider to price models: each is priced at 1 to 2 cents. */
async function priceEach(page: Page, asked: EstimateBody[] = []) {
  await page.route("**/api/model-tests/estimate", async (route: Route) => {
    const body = route.request().postDataJSON() as EstimateBody;
    asked.push(body);
    const lines = body.runs.flatMap((run) =>
      run.models.map((model) => ({
        setting: run.setting,
        model,
        role: "tested",
        low_usd: 0.01,
        high_usd: 0.02,
        reason: null,
      }))
    );
    await route.fulfill({
      json: {
        low_usd: 0.01 * lines.length,
        high_usd: 0.02 * lines.length,
        lines,
      },
    });
  });
  return asked;
}

interface EstimateBody {
  write?: { writer_model: string; sample_size: number } | null;
  runs: { setting: string; models: string[] }[];
}

async function openBackgroundReport(page: Page) {
  await openPane(page);
  await page
    .getByTestId("model-test-run")
    .filter({ hasText: "Background" })
    .getByRole("button", { name: "Open" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Background", exact: true })
  ).toBeVisible();
}

/** The first summary's row, open: a hostile output and a 20 kB one. */
async function openFirstSummary(page: Page) {
  await page
    .getByTestId("model-test-item")
    .filter({ hasText: "Why Your Sourdough Is Dense" })
    .first()
    .getByRole("button", { expanded: false })
    .click();
}

test("the pane lists the seeded runs", async ({ page }) => {
  await openPane(page);
  const runs = page.getByTestId("model-test-run");
  await expect(runs).toHaveCount(4);
  await expect(runs.nth(0)).toContainText("Assistant");
  await expect(runs.nth(0)).toContainText("failed");
  await expect(runs.nth(0)).toContainText(
    "AI provider rejected credentials (auth)"
  );
  await expect(runs.nth(1)).toContainText("Assistant");
  await expect(runs.nth(2)).toContainText("Background");
  await expect(runs.nth(2)).toContainText(`${FIRST}, ${SECOND}`);
  await expect(runs.nth(3)).toContainText("Test set");
  await expect(page.getByText("2 videos · written")).toBeVisible();
});

test("Delete removes a finished run and its report", async ({ page }) => {
  const overview = await page.request.get("/api/model-tests");
  const { runs } = (await overview.json()) as {
    runs: { items: { id: number; kind: string }[] };
  };
  const { id } = runs.items.find((run) => run.kind === "background")!;
  await openPane(page);
  await page
    .getByTestId("model-test-run")
    .filter({ hasText: "Background" })
    .getByRole("button", { name: "Delete" })
    .click();
  const dialog = page.getByRole("dialog", {
    name: "Delete this background report?",
  });
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByTestId("model-test-run")).toHaveCount(3);
  await expect(
    page.getByTestId("model-test-run").filter({ hasText: "Background" })
  ).toHaveCount(0);
  expect((await page.request.get(`/api/model-tests/runs/${id}`)).status()).toBe(
    404
  );
});

test("Basic says which model to use from each setting's last test", async ({
  page,
}) => {
  await page.goto(PANE);
  // The seeded Background run: FIRST covers every fact and tag, SECOND half
  // the facts and fails tags.
  const background = page.getByTestId("verdict-background");
  await expect(background).toContainText(`Background: use ${FIRST}`);
  await expect(background).toContainText("Best score.");
  await expect(background).toContainText("100%");
  await expect(background).toContainText("25%");
  await background.getByRole("button", { name: "Full report →" }).click();
  await expect(
    page.getByRole("heading", { name: "Background", exact: true })
  ).toBeVisible();
  await expect(page.getByTestId("verdict-background")).toContainText(
    `Use ${FIRST}`
  );
  // The Assistant's newest run failed: that is what it shows.
  await page.getByRole("button", { name: "← Compare models" }).click();
  await expect(page.getByTestId("verdict-assistant")).toContainText(
    "Assistant: the test failed"
  );
});

test("Basic starts with the models picked, writing a test set first when there is none", async ({
  page,
}) => {
  await openRouter(page);
  const asked = await priceEach(page);
  await page.route(
    (url) => url.pathname === "/api/model-tests",
    async (route: Route) => {
      const response = await route.fetch();
      const body = await response.json();
      body.test_set = null;
      body.defaults.writer = "openai/gpt-6.1-terra";
      body.defaults.settings.background = { current: FIRST, recommended: "" };
      await route.fulfill({ response, json: body });
    }
  );
  // e2e runs no worker: the start is answered here, so nothing is queued.
  const started: EstimateBody[] = [];
  await page.route("**/api/model-tests/runs", async (route: Route) => {
    started.push(route.request().postDataJSON() as EstimateBody);
    await route.fulfill({ json: { items: [] } });
  });
  await page.goto(PANE);
  const background = page.getByTestId("compare-background");
  await expect(background.getByText("In use")).toBeVisible();
  await expect(
    page.getByText("First writes a test set from 30 of your videos")
  ).toBeVisible();

  await page
    .getByTestId("compare-embedding")
    .getByRole("button", { name: "Remove openai/text-embedding-3-small" })
    .click();
  await background.getByRole("button", { name: "+ Add" }).click();
  await background.getByRole("button", { name: "Type a model name" }).click();
  const added = background.getByRole("textbox", {
    name: "Add a background model",
  });
  await added.fill(SECOND);
  await added.press("Enter");
  await expect(background.getByText(SECOND)).toBeVisible();
  await expect.poll(() => asked[asked.length - 1]?.runs.length).toBeTruthy();
  await expect(page.getByText("Estimated cost:")).toBeVisible();

  await page.getByRole("button", { name: "Start", exact: true }).click();
  await expect.poll(() => started.length).toBe(1);
  expect(started[0].write).toEqual({
    writer_model: "openai/gpt-6.1-terra",
    sample_size: 30,
  });
  expect(started[0].runs.map((r) => r.setting)).not.toContain("embedding");
  expect(
    started[0].runs.find((r) => r.setting === "background")?.models
  ).toEqual([FIRST, SECOND]);
  // The page may be asking again: let the answers above finish first.
  await page.unrouteAll({ behavior: "wait" });
});

test("Cancel stops the newest job first, the running one last", async ({
  page,
}) => {
  // Each cancel waits for the lists to refresh: cancelling the running one
  // first would let the worker start the next before its cancel came.
  await page.route(
    (url) => url.pathname === "/api/model-tests",
    async (route: Route) => {
      const response = await route.fetch();
      const body = await response.json();
      const like = body.runs.items[0];
      const job = (id: number, kind: string, status: string) => ({
        ...like,
        id,
        kind,
        status,
        error: null,
        finished_at: null,
      });
      body.runs.items = [
        job(903, "assistant", "queued"),
        job(902, "background", "queued"),
        job(901, "test_set", "running"),
        ...body.runs.items,
      ];
      await route.fulfill({ response, json: body });
    }
  );
  const cancelled: number[] = [];
  await page.route("**/api/model-tests/runs/*/cancel", async (route: Route) => {
    const id = Number(route.request().url().split("/").at(-2));
    cancelled.push(id);
    await route.fulfill({ json: {} });
  });
  await page.goto(PANE);
  await page
    .getByTestId("compare-progress")
    .getByRole("button", { name: "Cancel" })
    .click();
  await expect.poll(() => cancelled).toEqual([903, 902, 901]);
  // The lists are polled while jobs are queued: a reply still in flight at
  // the end must not fail the test once the page is gone.
  await page.unrouteAll({ behavior: "ignoreErrors" });
});

test("Basic keeps the models picked: Cancel adds none, Use drops none", async ({
  page,
}) => {
  await page.goto(PANE);
  const background = page.getByTestId("compare-background");
  const add = async (model: string) => {
    await background.getByRole("button", { name: "+ Add" }).click();
    await background
      .getByRole("textbox", { name: "Add a background model" })
      .fill(model);
  };
  await add("x/typed-then-cancelled");
  await background.getByRole("button", { name: "Cancel" }).click();
  await expect(
    background.getByRole("textbox", { name: "Add a background model" })
  ).toBeHidden();
  await expect(background.getByText("x/typed-then-cancelled")).toHaveCount(0);

  await add("x/kept");
  await background
    .getByRole("textbox", { name: "Add a background model" })
    .press("Enter");
  await expect(background.getByText("x/kept")).toBeVisible();
  // Using a model changes what is in use: the models picked stay.
  const verdict = page.getByTestId("verdict-background");
  await verdict.getByRole("button", { name: `Use ${SECOND}` }).click();
  await expect(
    verdict.getByRole("listitem").filter({ hasText: SECOND })
  ).toContainText("In use");
  await expect(background.getByText("x/kept")).toBeVisible();
});

test("the browser remembers Advanced", async ({ page }) => {
  await openPane(page);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await page.getByRole("switch", { name: "Advanced" }).click();
  await expect(page.getByTestId("compare-background")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("compare-background")).toBeVisible();
});

test("the estimate updates when a model is added", async ({ page }) => {
  await openRouter(page);
  const asked = await priceEach(page);
  await openPane(page);
  const background = page.getByTestId("model-test-background");
  await expect(background).toContainText("$0.010–$0.020");

  await background.getByRole("button", { name: "Add model" }).click();
  await background
    .getByRole("button", { name: "Type a model name" })
    .last()
    .click();
  const typed = background.getByRole("textbox", {
    name: "Background model 2",
    exact: true,
  });
  await typed.fill(SECOND);
  await typed.press("Tab");

  await expect(background).toContainText("$0.020–$0.040");
  const last = asked[asked.length - 1];
  expect(last.runs.find((r) => r.setting === "background")?.models).toEqual([
    FIRST,
    SECOND,
  ]);
});

test("the pane warns before a test that would mislead", async ({ page }) => {
  // The defaults the pane starts from, set here rather than in the shared
  // server's AI settings; with no model list, each model field is a text box.
  let embedding = "openai/text-embedding-3-small";
  await page.route("**/api/ai/test", (route) =>
    route.fulfill({ json: { ok: true, models: [] } })
  );
  await page.route(
    (url) => url.pathname === "/api/model-tests",
    async (route: Route) => {
      const response = await route.fetch();
      const body = await response.json();
      body.defaults.judge = "openai/gpt-6-luna";
      body.defaults.settings.embedding.current = embedding;
      body.defaults.settings.assistant = {
        current: FIRST,
        recommended: SECOND,
      };
      await route.fulfill({ response, json: body });
    }
  );
  await openPane(page);
  const assistant = page.getByTestId("model-test-assistant");
  const selfJudged = assistant.getByText("The judge is also tested here");
  await expect(assistant.getByText("No embedding model is set")).toBeHidden();
  await expect(selfJudged).toBeHidden();
  const judge = assistant.getByRole("textbox", { name: "Judge", exact: true });
  await judge.fill(SECOND);
  await judge.press("Tab");
  await expect(selfJudged).toBeVisible();

  // Without an embedding model Ask is left out, but the judge still grades
  // the answers about Horde.
  embedding = "";
  await page.reload();
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
  await expect(assistant.getByText("No embedding model is set")).toBeVisible();
  await expect(selfJudged).toBeHidden();
  await judge.fill(SECOND);
  await judge.press("Tab");
  await expect(selfJudged).toBeVisible();
});

test("the report puts the models side by side", async ({ page }) => {
  await openBackgroundReport(page);
  const summary = page.getByRole("table");
  await expect(
    summary.getByRole("columnheader", { name: FIRST })
  ).toBeVisible();
  await expect(
    summary.getByRole("columnheader", { name: SECOND })
  ).toBeVisible();
  await expect(summary).toContainText("failed: AI provider rate limited");
  await expect(
    summary.getByRole("button", { name: `Use ${FIRST}` })
  ).toBeVisible();

  await openFirstSummary(page);
  const item = page
    .getByTestId("model-test-item")
    .filter({ hasText: "Why Your Sourdough Is Dense" })
    .first();
  await expect(item).toContainText("Expected: mentions poke test");
  await expect(item).toContainText("Missing: weak starter");
  await expect(item.getByText(FIRST, { exact: true })).toBeVisible();
  await expect(item.getByText(SECOND, { exact: true })).toBeVisible();
});

test("Ask is scored by the judge, with half a point for partly", async ({
  page,
}) => {
  await openPane(page);
  await page
    .getByTestId("model-test-run")
    .filter({ hasText: "Assistant" })
    .filter({ hasText: FIRST })
    .getByRole("button", { name: "Open" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Assistant", exact: true })
  ).toBeVisible();
  // One answer is right in other words than the key's: the judge gives it
  // the full point. The other is partly right and earns half.
  const summary = page.getByRole("table");
  await expect(summary).toContainText("75%");
  await expect(
    page.getByText("answer quality · Judge: openai/gpt-6-luna")
  ).toBeVisible();

  const items = page.getByTestId("model-test-item");
  const full = items.filter({
    hasText: "How do you tell if the dough is proofed?",
  });
  await expect(full).toContainText("100%");
  await full.getByRole("button", { expanded: false }).click();
  await expect(full).not.toContainText("Missing:");

  const half = items.filter({ hasText: "How do you true a wheel at home?" });
  await expect(half).toContainText("50%");
  await half.getByRole("button", { expanded: false }).click();
  await expect(half).toContainText("Missing: Check the spoke tension");
  // Each answer shows its points, never a right-or-wrong label.
  await expect(items.getByText(/^(right|partly|wrong)$/)).toHaveCount(0);
});

test("answers about Horde: a broken button earns nothing, the judge says why", async ({
  page,
}) => {
  await openPane(page);
  await page
    .getByTestId("model-test-run")
    .filter({ hasText: "Assistant" })
    .filter({ hasText: FIRST })
    .getByRole("button", { name: "Open" })
    .click();
  await expect(
    page.getByText("answer quality · built-in set · Judge: openai/gpt-6-luna")
  ).toBeVisible();
  // The judge found the answer right, but its button leads nowhere.
  const item = page
    .getByTestId("model-test-item")
    .filter({ hasText: "Restore deleted" });
  await expect(item).toContainText("0%");
  await item.getByRole("button", { expanded: false }).click();
  await expect(item).toContainText(
    "Offers a button that does not work, or links a video under another's title: no points."
  );
  // Only a verdict short of right is explained.
  await expect(item).not.toContainText("Judge:");

  const half = page
    .getByTestId("model-test-item")
    .filter({ hasText: "Change password" });
  await expect(half).toContainText("50%");
  await half.getByRole("button", { expanded: false }).click();
  await expect(half).toContainText(
    "Judge: It opens the account page but not Password."
  );
});

test("report shows model output as text", async ({ page }) => {
  await openBackgroundReport(page);
  await openFirstSummary(page);
  const item = page.getByTestId("model-test-item").first();
  await expect(
    item.getByText("<b>bold</b><script>window.__pwned=1</script>", {
      exact: false,
    })
  ).toBeVisible();
  await expect(item.locator("b, script")).toHaveCount(0);
  expect(
    await page.evaluate(
      () => (window as unknown as { __pwned?: number }).__pwned
    )
  ).toBeUndefined();
});

test("Show all reveals a long answer", async ({ page }) => {
  await openBackgroundReport(page);
  await openFirstSummary(page);
  const item = page.getByTestId("model-test-item").first();
  const long = item.getByText(/^The crumb is gummy/);
  const clipped = (await long.boundingBox())?.height ?? 0;
  await item.getByRole("button", { name: "Show all" }).click();
  await expect(item.getByRole("button", { name: "Show less" })).toBeVisible();
  const whole = (await long.boundingBox())?.height ?? 0;
  expect(whole).toBeGreaterThan(clipped * 5);
});

test("the test set view lists the dropped reasons", async ({ page }) => {
  await openPane(page);
  await page.getByRole("button", { name: "View", exact: true }).click();
  await expect(page.getByTestId("test-set-video")).toHaveCount(2);
  await expect(page.getByTestId("test-set-video").first()).toContainText(
    "Its summary says"
  );
  const dropped = page.getByTestId("test-set-dropped");
  await expect(dropped).toContainText("Lo-fi beats to bake to");
  await expect(dropped).toContainText(
    "chapters: its captions read like song lyrics"
  );
  await page.getByRole("button", { name: "← Compare models" }).click();
  await expect(page.getByRole("heading", { name: "Runs" })).toBeVisible();
});

test("a member does not see Compare models", async ({ browser, baseURL }) => {
  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  await member.goto(PANE);
  await expect(
    member.getByRole("heading", { name: "Settings", level: 1 })
  ).toBeVisible();
  await expect(member.getByText("Model tests", { exact: true })).toHaveCount(0);
  await expect(member.getByText("Compare models")).toHaveCount(0);
  const api = await member.request.get("/api/model-tests");
  expect(api.status()).toBe(403);
  await ctx.close();
});
