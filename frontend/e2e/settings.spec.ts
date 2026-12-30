import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Page } from "@playwright/test";
import { contextAs, CSRF_HEADERS, expect, test, videoCard } from "./fixtures";
import { CUSTOM_CSS_PLACEHOLDER } from "../src/customCss";

/**
 * The response to the PATCH /api/settings that carries `field` set to `value`.
 *
 * Preference changes are sent debounced and the whole `ui` blob goes in every
 * request, so an earlier change (the progress-expiry save re-syncs its own
 * value 300 ms later) produces a PATCH of its own. Matching "any PATCH" can
 * resolve on that one, with the new preference still unsent; reloading then
 * loses it, exactly as a user who reloads within the debounce would.
 */
async function waitForSettingsPatch(
  page: import("@playwright/test").Page,
  field: string,
  value: string | boolean
) {
  return page.waitForResponse((response) => {
    const request = response.request();
    if (
      !response.url().includes("/api/settings") ||
      request.method() !== "PATCH" ||
      !response.ok()
    ) {
      return false;
    }
    const ui = (request.postDataJSON() as { ui?: Record<string, unknown> }).ui;
    return ui?.[field] === value;
  });
}

test("appearance changes theme and loading animation", async ({ page }) => {
  await page.goto("/settings?tab=appearance");
  await expect(
    page.getByRole("heading", { name: "Settings", level: 1 })
  ).toBeVisible();
  await page.getByRole("button", { name: "Theme" }).click();
  await page.getByRole("option", { name: "OLED (true black)" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "oled");
  // The phone status bar follows the theme's page background.
  await expect(page.locator('meta[name="theme-color"]')).toHaveAttribute(
    "content",
    "rgb(0 0 0)"
  );

  const helix = page
    .getByRole("group", { name: "Loading animation" })
    .getByRole("button", { name: "Helix" });
  await helix.click();
  await expect(helix).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("Helix", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Font" })).toBeVisible();
  await expect(page.getByLabel("Background animation").first()).toBeVisible();
});

test("a theme picked with the mouse grows from its option; keys just switch", async ({
  page,
}) => {
  await page.goto("/settings?tab=appearance");
  type Log = { reveals: string[]; clicked: string[] };
  // Note where each view transition starts its circle, and the centre of
  // the option under each click (measured as it is clicked: the menu is
  // still moving in when Playwright could measure it from outside).
  await page.evaluate(() => {
    const log: Log = { reveals: [], clicked: [] };
    (window as Window & { revealLog?: Log }).revealLog = log;
    document.addEventListener(
      "click",
      (e) => {
        const option =
          e.target instanceof Element
            ? e.target.closest('[role="option"]')
            : null;
        if (!option) return;
        const r = option.getBoundingClientRect();
        log.clicked.push(`${r.left + r.width / 2}px,${r.top + r.height / 2}px`);
      },
      true
    );
    const start = document.startViewTransition.bind(document);
    document.startViewTransition = (update) => {
      const style = document.documentElement.style;
      log.reveals.push(
        `${style.getPropertyValue("--theme-reveal-x")},${style.getPropertyValue("--theme-reveal-y")}`
      );
      return start(update);
    };
  });
  const log = () =>
    page.evaluate(() => (window as Window & { revealLog?: Log }).revealLog!);
  const html = page.locator("html");
  const trigger = page.getByRole("button", { name: "Theme" });

  await trigger.click();
  await page.getByRole("option", { name: "Minimal Neutrals + Teal" }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  const { reveals, clicked } = await log();
  expect(clicked).toHaveLength(1);
  expect(reveals).toEqual(clicked);
  // The mark that scopes the reveal's CSS goes once it has played.
  await expect(html).not.toHaveAttribute("data-theme-reveal");

  // Arrow keys on the closed picker step through themes without a reveal.
  await trigger.focus();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await expect(html).not.toHaveAttribute("data-theme", "light");
  expect((await log()).reveals).toHaveLength(1);
});

test("the theme list shows the current theme, and Escape and Back bring it back", async ({
  page,
}) => {
  // Back closes a list where there is no room for a mouse.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/settings?tab=appearance");
  const html = page.locator("html");
  const trigger = page.getByRole("button", { name: "Theme" });
  const list = page.getByRole("listbox");
  const chosen = list.locator("[aria-selected='true']");
  await trigger.click();
  await page.getByRole("option", { name: "Minimal Neutrals + Teal" }).click();
  await expect(html).toHaveAttribute("data-theme", "light");
  await expect(list).toHaveCount(0);

  // It is below the first ones the list has room for.
  await trigger.press("Enter");
  await expect(chosen).toHaveText("Minimal Neutrals + Teal");
  await expect(chosen).toBeInViewport({ ratio: 1 });
  for (const close of [
    () => page.keyboard.press("Escape"),
    () => page.goBack(),
  ]) {
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("ArrowDown");
    await expect(html).toHaveAttribute("data-theme", "mocha");
    await expect(chosen).toBeInViewport({ ratio: 1 });
    await close();
    await expect(html).toHaveAttribute("data-theme", "light");
    await expect(list).toHaveCount(0);
    await expect(page).toHaveURL(/\/settings/);
    await trigger.press("Enter");
    await expect(chosen).toBeInViewport({ ratio: 1 });
  }

  // Enter keeps the one the keys stopped at, and Escape has nothing to undo
  // when the list was only opened again.
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(list).toHaveCount(0);
  await expect(html).not.toHaveAttribute("data-theme", "light");
  const kept = await html.getAttribute("data-theme");
  await trigger.press("Enter");
  await expect(chosen).toBeInViewport({ ratio: 1 });
  await page.keyboard.press("Escape");
  await expect(list).toHaveCount(0);
  await expect(html).toHaveAttribute("data-theme", kept!);
});

test("a background shows only its own controls, and they stick", async ({
  page,
}) => {
  await page.goto("/settings?tab=appearance");
  const picker = page.getByRole("button", { name: /^Background animation:/ });
  // Nothing to tune until an animation is picked.
  await expect(page.getByRole("slider", { name: "Intensity" })).toHaveCount(0);

  await picker.click();
  // One list: None and Custom image, then every animation by name.
  const names = await page.getByRole("option").allTextContents();
  expect(names.slice(0, 2)).toEqual(["None", "Custom image"]);
  const animations = names.slice(2);
  expect(animations).toEqual([...animations].sort());
  expect(animations).toHaveLength(14);
  await page.getByRole("option", { name: "Rain" }).click();
  await expect(page.locator('canvas[data-horde="background"]')).toBeVisible();
  await expect(page.getByRole("slider", { name: "Intensity" })).toBeVisible();
  const angle = page.getByRole("slider", { name: "Angle" });
  const saved = waitForSettingsPatch(page, "background_effect", "rain");
  await angle.focus();
  await angle.press("ArrowRight");
  const tilted = await angle.inputValue();
  await saved;

  // Another animation has its own sliders, not Rain's.
  await picker.click();
  await page.getByRole("option", { name: "Mesh gradient" }).click();
  await expect(angle).toHaveCount(0);
  await expect(page.getByRole("button", { name: "RGB wave" })).toBeVisible();

  // Rain remembers its angle.
  await picker.click();
  await page.getByRole("option", { name: "Rain" }).click();
  await expect(angle).toHaveValue(tilted);
  await page.reload();
  await expect(angle).toHaveValue(tilted);
});

test("motion options apply and stick", async ({ page }) => {
  await page.goto("/settings?tab=appearance");
  const saved = waitForSettingsPatch(page, "nav_indicator", "focus");
  await page
    .locator('[data-setting="nav-indicator"]')
    .getByRole("button", { name: "Focus" })
    .click();
  await expect(page.locator("html")).toHaveAttribute(
    "data-nav-indicator",
    "focus"
  );
  await saved;
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute(
    "data-nav-indicator",
    "focus"
  );
});

test("Spotlight lights the card under the mouse, and not under reduced motion", async ({
  page,
}) => {
  await page.goto("/settings?tab=appearance");
  const saved = waitForSettingsPatch(page, "hover_motion", "spotlight");
  await page
    .locator('[data-setting="hover-motion"]')
    .getByRole("button", { name: "Spotlight" })
    .click();
  await saved;
  await page.goto("/");
  const html = page.locator("html");
  await expect(html).toHaveAttribute("data-hover-motion", "spotlight");

  // Continue watching lands above the grid: hover once nothing moves.
  await expect(
    page.getByRole("heading", { name: "Continue watching" })
  ).toBeVisible();
  const card = videoCard(page, "Paper Kites");
  // hover() also waits for the card to finish rising in.
  await card.hover({ position: { x: 30, y: 10 } });
  // The light sits where the mouse is, on this card only.
  await expect
    .poll(() =>
      card.evaluate((el) =>
        ["--spotlight-x", "--spotlight-y"].map((v) =>
          Math.round(parseFloat(el.style.getPropertyValue(v)))
        )
      )
    )
    .toEqual([30, 10]);
  // Only the light reads where the mouse is: the card's contents do not
  // inherit it, so a move restyles the light and nothing else.
  expect(
    await card.evaluate((el) =>
      getComputedStyle(el, "::after").getPropertyValue("--spotlight-x")
    )
  ).toBe("30px");
  expect(
    await card.evaluate((el) =>
      getComputedStyle(el.firstElementChild!).getPropertyValue("--spotlight-x")
    )
  ).not.toBe("30px");
  const light = (title: string) =>
    videoCard(page, title)
      .evaluate((el) => getComputedStyle(el, "::after").opacity)
      .then(Number);
  await expect.poll(() => light("Paper Kites")).toBe(1);
  expect(await light("Cedar Notes")).toBe(0);

  // Reduced motion turns hover motion off: no light at all.
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect(html).toHaveAttribute("data-hover-motion", "off");
  expect(
    await card.evaluate((el) => getComputedStyle(el, "::after").content)
  ).toBe("none");
});

test("Liquid glass puts the menus on glass, and sticks", async ({ page }) => {
  await page.goto("/settings?tab=appearance");
  const saved = page.waitForResponse(
    (r) => r.url().endsWith("/api/settings") && r.request().method() === "PATCH"
  );
  await page.getByRole("switch", { name: /Liquid glass/ }).click();
  await saved;
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("data-liquid-glass", "on");
  await page.locator("header button[aria-haspopup='menu']").last().click();
  const menu = page.getByRole("menu", { name: "Account" });
  await expect(menu.locator(".liquid-glass-legible")).toHaveAttribute(
    "data-refract",
    ""
  );
  await expect(menu).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
});

/** Liquid glass on or off for the signed-in account, through the API. */
async function setLiquidGlass(page: Page, on: boolean) {
  const res = await page.request.patch("/api/settings", {
    headers: CSRF_HEADERS,
    data: { ui: { liquid_glass: on } },
  });
  expect(res.ok()).toBeTruthy();
}

test.describe("glass maps", () => {
  test.use({ deviceScaleFactor: 2 });

  test("are drawn at the glass's own size and released with it", async ({
    page,
  }) => {
    await page.addInitScript(() => {
      const urls = { made: [] as string[], freed: [] as string[] };
      (window as Window & { glassUrls?: typeof urls }).glassUrls = urls;
      const make = URL.createObjectURL.bind(URL);
      const free = URL.revokeObjectURL.bind(URL);
      URL.createObjectURL = (obj) => {
        const url = make(obj);
        urls.made.push(url);
        return url;
      };
      URL.revokeObjectURL = (url) => {
        urls.freed.push(url);
        free(url);
      };
    });
    await setLiquidGlass(page, true);
    try {
      await page.goto("/");
      await page.locator("header button[aria-haspopup='menu']").last().click();
      const menu = page.getByRole("menu", { name: "Account" });
      const layer = menu.locator(".liquid-glass-legible");
      await expect(layer).toHaveAttribute("data-refract", "");
      // An object URL, not a data URL encoded on the main thread, and one
      // pixel of map per CSS pixel even on a 2x screen (the map is smooth).
      const href = await menu.locator("feImage").getAttribute("href");
      expect(href).toMatch(/^blob:/);
      const sizes = await layer.evaluate(async (el, url) => {
        const img = new Image();
        img.src = url;
        await img.decode();
        return [
          [img.naturalWidth, img.naturalHeight],
          [el.offsetWidth, el.offsetHeight],
        ];
      }, href!);
      expect(sizes[0]).toEqual(sizes[1]);
      // Closing the menu lets its map go.
      await page.keyboard.press("Escape");
      await expect(menu).toHaveCount(0);
      await expect
        .poll(() =>
          page.evaluate(
            () =>
              (window as Window & { glassUrls?: { freed: string[] } })
                .glassUrls!.freed
          )
        )
        .toContain(href);
    } finally {
      await setLiquidGlass(page, false);
    }
  });
});

test("glass never fades as a whole, so its blur always has a backdrop", async ({
  page,
}) => {
  await setLiquidGlass(page, true);
  try {
    await page.goto("/");
    // Every transition slowed down, so one fading a glass host (or anything
    // around one) is caught while it runs.
    await page.addStyleTag({
      content: "*, *::before, *::after { transition-duration: 3s !important; }",
    });
    const fadingGlass = () =>
      page.evaluate(() =>
        document
          .getAnimations()
          .filter(
            (a) =>
              a instanceof CSSTransition &&
              a.transitionProperty === "opacity" &&
              a.playState === "running"
          )
          .map((a) => (a.effect as KeyframeEffect).target)
          .filter(
            (el): el is Element =>
              el instanceof Element && el.querySelector(".liquid-glass") != null
          )
          .map((el) => el.className.toString().slice(0, 80))
      );
    // The selection bar slides in, its menu opens, the dialog scales in.
    await page.getByRole("button", { name: "Select", exact: true }).click();
    await videoCard(page, "Kiln fire").click();
    await expect(page.getByText("1 selected")).toBeVisible();
    expect(await fadingGlass()).toEqual([]);
    await page.getByRole("button", { name: "+ Playlist" }).click();
    await expect(
      page.getByRole("menu", { name: "Add to playlist" })
    ).toBeVisible();
    expect(await fadingGlass()).toEqual([]);
    await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "Delete", exact: true }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    expect(await fadingGlass()).toEqual([]);
  } finally {
    await setLiquidGlass(page, false);
  }
});

test("the confirmation dialog's glass stays behind it as it scrolls", async ({
  page,
}) => {
  await setLiquidGlass(page, true);
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "Select", exact: true }).click();
    await videoCard(page, "Kiln fire").click();
    await page.getByRole("button", { name: "Delete", exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toBeVisible();
    // Too short a window for the dialog: its contents scroll to the end.
    await page.setViewportSize({ width: 1440, height: 200 });
    await expect
      .poll(() =>
        dialog.evaluate((el) => {
          let scrolled = false;
          for (const node of [el, ...el.querySelectorAll("*")]) {
            if (node.scrollHeight > node.clientHeight + 1) {
              node.scrollTop = node.scrollHeight;
              scrolled ||= node.scrollTop > 0;
            }
          }
          return scrolled;
        })
      )
      .toBe(true);
    const glass = dialog.locator(".liquid-glass");
    const covers = async () => {
      const [box, layer] = await Promise.all([
        dialog.boundingBox(),
        glass.boundingBox(),
      ]);
      return (
        layer!.y <= box!.y + 1 &&
        layer!.y + layer!.height >= box!.y + box!.height - 1
      );
    };
    await expect.poll(covers).toBe(true);
  } finally {
    await setLiquidGlass(page, false);
  }
});

test("no text keeps its size when everything is made larger", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({ fontSize: "xl", textSize: "xl" })
    )
  );
  // The smallest text there is is 9px, 14px at this size.
  const small = () =>
    page.evaluate(() => {
      const found = new Set<string>();
      const size = (el: Element) => parseFloat(getComputedStyle(el).fontSize);
      const walk = document.createTreeWalker(
        document.body,
        NodeFilter.SHOW_TEXT
      );
      while (walk.nextNode()) {
        const el = walk.currentNode.parentElement!;
        const text = walk.currentNode.textContent!.trim();
        if (text && el.getClientRects().length > 0 && size(el) < 14)
          found.add(`${size(el)}px: ${text}`);
      }
      for (const el of document.querySelectorAll("input, textarea"))
        if (el.getClientRects().length > 0 && size(el) < 16)
          found.add(`${size(el)}px: ${el.getAttribute("aria-label")}`);
      return [...found];
    });
  for (const [path, shown] of [
    ["/", page.getByText("1080p").first()],
    ["/settings", page.getByRole("textbox", { name: "Custom CSS" })],
    ["/settings?tab=library", page.getByText("Most compatible")],
    ["/history", page.getByText("12 AM", { exact: true })],
  ] as const) {
    await page.goto(path);
    await expect(shown).toBeVisible();
    expect(await small(), path).toEqual([]);
  }
});

test("text size and card size change without the interface size", async ({
  page,
}) => {
  const fontPx = (selector: string) =>
    page
      .locator(selector)
      .first()
      .evaluate((el) => parseFloat(getComputedStyle(el).fontSize));
  const columns = () =>
    page
      .locator(".video-grid")
      .first()
      .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" "));
  const pick = async (group: string, step: string, field: string) => {
    const saved = waitForSettingsPatch(page, field, step.toLowerCase());
    await page
      .getByRole("group", { name: group })
      .getByRole("button", { name: step, exact: true })
      .click();
    await saved;
  };

  await page.goto("/");
  await expect(page.locator(".video-grid").first()).toBeVisible();
  const before = await columns();

  await page.goto("/settings?tab=appearance");
  const label = '[data-setting="text-size"] p';
  const textBefore = await fontPx(label);
  await pick("Text size", "XL", "text_size");
  expect(await fontPx("html")).toBe(16);
  expect(await fontPx(label)).toBeCloseTo(textBefore * 1.25, 1);

  await pick("Card size", "XL", "card_size");
  expect(await fontPx("html")).toBe(16);
  await page.goto("/");
  await expect(page.locator(".video-grid").first()).toBeVisible();
  const after = await columns();
  expect(after.length).toBeLessThan(before.length);
  expect(parseFloat(after[0])).toBeGreaterThan(parseFloat(before[0]));

  // Sizes are saved with the account: put them back for the other tests.
  await page.goto("/settings?tab=appearance");
  await pick("Text size", "Medium", "text_size");
  await pick("Card size", "Medium", "card_size");
});

test("settings search finds a background by name", async ({ page }) => {
  await page.goto("/settings?tab=playback");
  await page.getByLabel("Search settings").fill("northern lights");
  await expect(
    page.getByRole("button", { name: /^Background animation:/ })
  ).toBeVisible();
});

test("the panel blur slider changes the blur on panels", async ({ page }) => {
  await page.goto("/settings?tab=appearance");
  const slider = page.getByRole("slider", { name: "Panel blur" });
  // The top bar blurs from a layer behind its contents (`::before`), so the
  // menus that hang below it blur the page; the slider must reach that layer.
  const header = page.locator("header.ui-panel").first();
  const backdrop = () =>
    header.evaluate((el) => getComputedStyle(el, "::before").backdropFilter);

  await slider.fill("1");
  await expect.poll(backdrop).toBe("blur(24px)");
  await slider.fill("0");
  await expect.poll(backdrop).toBe("blur(0px)");
});

test("settings search jumps to SponsorBlock", async ({ page }) => {
  await page.goto("/settings");
  await page.getByLabel("Search settings").fill("sponsorblock");
  await expect(
    page.getByRole("heading", { name: "SponsorBlock" })
  ).toBeVisible();
  await expect(page.getByText("Enable SponsorBlock")).toBeVisible();
});

test("settings search finds an AI feature by its own label", async ({
  page,
}) => {
  await page.goto("/settings");
  const search = page.getByLabel("Search settings");
  for (const label of ["AI video chat", "AI video summaries"]) {
    await search.fill(label.toLowerCase());
    await expect(page.getByText(label, { exact: true })).toBeVisible();
  }
});

test("library settings persist sort default, dates, and progress expiry", async ({
  page,
}) => {
  await page.goto("/");
  // Posted May 14, 2024: relative time on the card.
  await expect(videoCard(page, "Aurora Drift").first()).toContainText(
    /\b\d+y ago/
  );

  await page.goto("/settings?tab=library");
  await expect(
    page.getByRole("heading", { name: "Forget video progress after" })
  ).toBeVisible();
  await expect(page.getByText("Show dates on video cards")).toBeVisible();
  await expect(
    page.getByText("YouTube results in channel search")
  ).toBeVisible();

  const dates = page.getByRole("switch", { name: /Show dates on video cards/ });
  const saved = waitForSettingsPatch(page, "show_card_dates", false);
  await dates.click();
  await saved;

  const expiry = page
    .getByRole("heading", { name: "Forget video progress after" })
    .locator("xpath=..");
  await expiry.getByRole("spinbutton").fill("21");
  const expirySaved = page.waitForResponse(
    (response) =>
      response.url().includes("/api/settings") &&
      response.request().method() === "PATCH" &&
      response.ok()
  );
  await expiry.getByRole("button", { name: "Save" }).click();
  await expirySaved;

  const sort = page
    .getByRole("heading", { name: "Default video sort" })
    .locator("xpath=..");
  const sortSaved = waitForSettingsPatch(page, "default_library_sort", "title");
  await sort.getByRole("button", { name: "Title", exact: true }).click();
  await sortSaved;

  await page.evaluate(() => localStorage.removeItem("horde.library-sort"));
  await page.goto("/");
  await expect(videoCard(page, "Aurora Drift").first()).not.toContainText(
    /\b\d+y ago/
  );
  await expect(
    page.getByRole("button", { name: "Sort library" })
  ).toContainText("Title");

  await page.goto("/settings?tab=library");
  await expect(expiry.getByRole("spinbutton")).toHaveValue("21");
});

test("playback settings hide the watch description", async ({ page }) => {
  await page.goto("/");
  await videoCard(page, "Aurora Drift").first().click();
  await expect(page).toHaveURL(/\/watch\//);
  const watchUrl = page.url();
  await expect(page.getByText("Aurora over the ridge line.")).toBeVisible();

  await page.goto("/settings?tab=playback");
  await expect(
    page.getByRole("button", { name: "Default stream quality" })
  ).toBeVisible();
  await page.getByRole("button", { name: "Default stream quality" }).click();
  await page.getByRole("option", { name: "720p" }).click();
  await expect(
    page.getByRole("button", { name: "Default stream quality" })
  ).toContainText("720p");

  const toggle = page.getByRole("switch", { name: /Show description/ });
  const saved = waitForSettingsPatch(page, "show_description", false);
  await toggle.click();
  await saved;

  await page.goto(watchUrl);
  await expect(page.getByText("Aurora over the ridge line.")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Cold open/ })).toBeVisible();
});

test("AI panes and system status render without calling providers", async ({
  page,
}) => {
  await page.goto("/settings?tab=ai");
  await expect(page.getByRole("button", { name: "Providers" })).toBeVisible();
  await expect(page.getByLabel("AI provider URL")).toBeVisible();
  await page.getByRole("button", { name: "Features" }).click();
  await expect(page.getByText("AI video summaries")).toBeVisible();
  await expect(page.getByText("AI video chapters")).toBeVisible();
  await page.getByRole("button", { name: "Jobs" }).click();
  await expect(page.getByRole("heading", { name: "Run now" })).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "When to process new videos" })
  ).toBeVisible();

  await page.goto("/settings?tab=system");
  await expect(page.getByText("yt-dlp", { exact: true })).toBeVisible();
  await expect(page.getByText("Pending import")).toBeVisible();
  await expect(page.getByText("Active downloads")).toBeVisible();
  await expect(page.getByText("Cookies", { exact: true })).toBeVisible();
  // The message about YouTube's bot check sends people to this row.
  await expect(
    page.getByText("PO token provider", { exact: true }).locator("..")
  ).toHaveText(/Not set up$/);
  await page.getByRole("button", { name: "Reset Horde…" }).click();
  const dialog = page.getByRole("dialog", { name: "Reset Horde?" });
  await expect(dialog).toBeVisible();
  // Both flavours need a typed phrase before the Reset button enables.
  const resetButton = dialog.getByRole("button", {
    name: "Reset",
    exact: true,
  });
  await expect(resetButton).toBeDisabled();
  await dialog.getByLabel("Type RESET to confirm").fill("RESET");
  await expect(resetButton).toBeEnabled();
  await dialog.getByRole("checkbox", { name: /Erase all media/ }).check();
  await expect(resetButton).toBeDisabled();
  await dialog.getByLabel("Type ERASE MEDIA to confirm").fill("RESET");
  await expect(resetButton).toBeDisabled();
  await dialog.getByLabel("Type ERASE MEDIA to confirm").fill("ERASE MEDIA");
  await expect(resetButton).toBeEnabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page).toHaveURL(/tab=system/);
});

test("a failed update check is not called up to date", async ({ page }) => {
  let failed = true;
  await page.route(/\/api\/updates(\?|$)/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: {
        ...(await response.json()),
        error: failed ? "GitHub request failed" : null,
      },
    });
  });
  await page.goto("/settings?tab=system");
  const check = page.getByRole("button", { name: "Check for updates" });
  const version = check.locator("..");
  const said = version.getByText("Could not check for updates");
  await expect(said).toBeVisible();
  await expect(page.getByText(/^(· )?up to date$/i)).toHaveCount(0);

  failed = false;
  await check.click();
  await expect(version.getByText("Up to date")).toBeVisible();
  await expect(said).toHaveCount(0);

  // Not the answer of the time before, when Horde itself does not answer.
  await page.route(/\/api\/updates(\?|$)/, (route) => route.abort());
  await check.click();
  await expect(said).toBeVisible();
  await expect(version.getByText("Up to date")).toHaveCount(0);
});

test("one line of custom CSS recolors the accent's text too", async ({
  page,
}) => {
  await page.addInitScript(() =>
    localStorage.setItem(
      "horde.settings",
      JSON.stringify({
        customCssEnabled: true,
        customCss: ":root { --accent: 255 120 40; }",
      })
    )
  );
  await page.goto("/playlists");
  const orange = "rgb(255, 120, 40)";
  await expect(
    page.getByRole("link", { name: "HORDE" }).getByText("HORDE")
  ).toHaveCSS("color", orange);
  await expect(
    page.getByRole("link", { name: /^Playlists/ }).locator("visible=true")
  ).toHaveCSS("color", orange);
});

test("the custom CSS examples recolor the whole accent in every theme", async ({
  page,
}) => {
  const read = (path: string) =>
    readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
  const recipe = /Warm accent[^`]*```css\n([^`]*)```/.exec(
    read("../../docs/settings/custom-css.md")
  )![1];
  const themes = Array.from(
    read("../src/index.css").matchAll(/^\[data-theme="(\w+)"\] \{$/gm),
    (match) => match[1]
  );
  expect(themes).toContain("light");
  await page.goto("/");
  for (const css of [CUSTOM_CSS_PLACEHOLDER, recipe]) {
    const kept = await page.evaluate(
      ([example, names]) => {
        const root = document.documentElement;
        const accents = ["", "-soft", "-deep", "-text"].map(
          (suffix) => `--accent${suffix}`
        );
        const colors = () =>
          accents.map((name) => getComputedStyle(root).getPropertyValue(name));
        const style = document.createElement("style");
        style.textContent = example;
        const found: string[] = [];
        for (const theme of ["default", ...names]) {
          root.setAttribute("data-theme", theme);
          const own = colors();
          document.head.append(style);
          colors().forEach((color, i) => {
            if (color === own[i]) found.push(`${theme} ${accents[i]}`);
          });
          style.remove();
        }
        return found;
      },
      [css, themes] as const
    );
    expect(kept, css).toEqual([]);
  }
});

test("a change made just before a reload is still saved", async ({ page }) => {
  await page.goto("/settings?tab=library");
  const sort = page
    .getByRole("heading", { name: "Default video sort" })
    .locator("xpath=..");
  await expect(sort).toBeVisible();
  await sort.getByRole("button", { name: "Title", exact: true }).click();
  // No wait for the debounced save: leaving the page must send it.
  await page.reload();
  await page.evaluate(() => localStorage.removeItem("horde.library-sort"));
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: "Sort library" })
  ).toContainText("Title");
  // The server has it too, not just this browser. The page shows the pending
  // change before its debounced re-send lands, so wait for the server.
  await expect
    .poll(
      async () =>
        (await (await page.request.get("/api/settings")).json()).ui
          .default_library_sort
    )
    .toBe("title");
});

test("a change still in flight when the page reloads is not overwritten by the server's older copy", async ({
  page,
}) => {
  // Hold the save back so the next page's read of the settings reaches the
  // server first, the order the reload race produces on a slow connection.
  const sent: string[] = [];
  await page.route("**/api/settings", async (route) => {
    const method = route.request().method();
    sent.push(`${method} ${Date.now()}`);
    if (method === "PATCH") await new Promise((r) => setTimeout(r, 1500));
    await route.continue().catch(() => undefined);
  });
  await page.goto("/settings?tab=library");
  const sort = page
    .getByRole("heading", { name: "Default video sort" })
    .locator("xpath=..");
  await expect(sort).toBeVisible();
  await sort.getByRole("button", { name: "Title", exact: true }).click();
  await page.reload();
  await page.evaluate(() => localStorage.removeItem("horde.library-sort"));
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: "Sort library" })
  ).toContainText("Title");
  await expect
    .poll(async () => {
      const res = await page.request.get("/api/settings");
      return (await res.json()).ui.default_library_sort;
    })
    .toBe("title");
});

test("Settings chooses the top bar's pages and order, for the account", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/settings?tab=appearance");
  const shown = page.getByRole("list", { name: "Pages in the top bar" });
  // Settings stays: nothing else in a wide bar leads to it.
  await expect(
    shown.getByRole("button", { name: "Remove Settings" })
  ).toBeDisabled();
  await shown.getByRole("button", { name: "Remove Import" }).click();
  await shown.getByRole("button", { name: "Remove Subscriptions" }).click();
  const saved = page.waitForResponse((response) => {
    const request = response.request();
    if (
      !response.url().includes("/api/settings") ||
      request.method() !== "PATCH" ||
      !response.ok()
    ) {
      return false;
    }
    const ui = (request.postDataJSON() as { ui?: Record<string, unknown> }).ui;
    return (ui?.nav_bar_items as string[] | undefined)?.[0] === "history";
  });
  const earlier = shown.getByRole("button", { name: "Move History earlier" });
  for (let i = 0; i < 2; i++) await earlier.click();
  // Focus follows the page to its new row; at the top, earlier is disabled.
  await expect(
    shown.getByRole("button", { name: "Move History later" })
  ).toBeFocused();
  await saved;
  await expect(shown.getByRole("listitem")).toHaveText([
    "History",
    "Home",
    "Playlists",
    "Offline",
    "Download",
    "Settings",
  ]);
  // Offline joins the bar only on a device with offline downloads.
  const bar = page.getByRole("banner");
  const barLinks = ["History", "Home", "Playlists", "Download", "Settings"];
  await expect(
    bar.getByRole("link", {
      name: /^(History|Home|Playlists|Download|Settings|Subscriptions|Import)\b/,
    })
  ).toHaveText(barLinks.map((name) => new RegExp(`^${name}`)));

  // A narrow window's menu still lists every page.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Toggle navigation menu" }).click();
  const menu = page.locator("[data-horde='nav-menu']");
  await expect(menu.getByRole("link", { name: /^Import\b/ })).toBeVisible();
  await expect(
    menu.getByRole("link", { name: "Subscriptions", exact: true })
  ).toBeVisible();

  // The choice follows the account to another browser.
  const other = await contextAs(browser, baseURL, "admin");
  try {
    const elsewhere = await other.newPage();
    await elsewhere.goto("/");
    await expect(
      elsewhere.getByRole("banner").getByRole("link", {
        name: /^(History|Home|Playlists|Download|Settings|Subscriptions|Import)\b/,
      })
    ).toHaveText(barLinks.map((name) => new RegExp(`^${name}`)));
  } finally {
    await other.close();
  }
});

test("a short top bar still gives way to the menu on a landscape phone", async ({
  page,
}) => {
  const saved = await page.request.patch("/api/settings", {
    headers: { "X-Horde-Request": "1" },
    data: { ui: { nav_bar_items: ["home", "settings"] } },
  });
  expect(saved.ok()).toBe(true);
  await page.setViewportSize({ width: 915, height: 412 });
  await page.goto("/");
  // Two links would fit, but every page would not: the menu lists them all.
  const menu = page.getByRole("button", { name: "Toggle navigation menu" });
  await expect(menu).toBeVisible();
  await menu.click();
  await expect(
    page
      .locator("[data-horde='nav-menu']")
      .getByRole("link", { name: "History" })
  ).toBeVisible();

  // A wide window shows just the chosen two.
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(menu).toHaveCount(0);
  await expect(
    page.getByRole("banner").getByRole("link", { name: "History" })
  ).toHaveCount(0);
});

test("a section's Reset button keeps clear of the text under it", async ({
  page,
}) => {
  const saved = await page.request.patch("/api/settings", {
    headers: { "X-Horde-Request": "1" },
    data: { ui: { nav_bar_items: ["home", "settings"] } },
  });
  expect(saved.ok()).toBe(true);
  await page.goto("/settings?tab=appearance");
  const section = page.locator("[data-setting='nav-bar']");
  const reset = section.getByRole("button", { name: "Reset" });
  const description = section.getByText("On wide screens.");
  await expect(reset).toBeVisible();
  const button = (await reset.boundingBox())!;
  const text = (await description.boundingBox())!;
  // The description used to start on the button's bottom edge.
  expect(text.y - (button.y + button.height)).toBeGreaterThanOrEqual(6);
});

test("an uploaded font becomes the interface font and can be removed again", async ({
  page,
  request,
}) => {
  const fonts = async () =>
    (await (await request.get("/api/fonts")).json()).items as {
      id: string;
      filename: string;
    }[];
  const fontStack = () =>
    page.evaluate(() =>
      document.documentElement.style.getPropertyValue("--font-sans")
    );
  // A real font file, so the browser can load and draw it.
  const woff2 = readFileSync(
    fileURLToPath(
      new URL(
        "../node_modules/@fontsource/oxanium/files/oxanium-latin-400-normal.woff2",
        import.meta.url
      )
    )
  );

  await page.goto("/settings?tab=appearance");
  await page.getByRole("button", { name: "Font" }).click();
  await page.getByRole("option", { name: "Add custom…" }).click();
  await page
    .getByText("Or upload a font file")
    .locator("xpath=..")
    .locator("input[type=file]")
    .setInputFiles({
      name: "Brand Face.woff2",
      mimeType: "font/woff2",
      buffer: woff2,
    });

  await expect(page.getByText("Saved “Brand Face”")).toBeVisible();
  const [saved] = await fonts();
  expect(saved.filename).toBe("Brand Face.woff2");
  await expect(page.getByRole("button", { name: "Font" })).toContainText(
    "Brand Face"
  );
  // The file is served back and drawn: the page's font is now this face.
  await expect.poll(fontStack).toContain(`HordeFont_${saved.id}`);

  await page.reload();
  await expect(page.getByRole("button", { name: "Font" })).toContainText(
    "Brand Face"
  );
  await expect.poll(fontStack).toContain(`HordeFont_${saved.id}`);

  await page.getByRole("button", { name: "Remove from dropdown" }).click();
  const confirm = page.getByRole("dialog", { name: "Remove this font?" });
  await expect(confirm).toContainText("its file is deleted from the server");
  await confirm.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("Removed custom font")).toBeVisible();
  expect(await fonts()).toEqual([]);
  await expect.poll(fontStack).not.toContain("HordeFont_");
});
