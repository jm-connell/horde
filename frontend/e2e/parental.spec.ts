import { contextAs, expect, test, videoCard } from "./fixtures";

test("an admin limits a member to chosen channels", async ({
  page,
  browser,
  baseURL,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  await controls
    .getByRole("switch", { name: "Limit member to chosen channels" })
    .click();
  await controls.getByLabel("Kiln").check();
  await controls.getByRole("button", { name: "Save allowed channels" }).click();
  await expect(page.getByText("member can watch 1 channel")).toBeVisible();

  const ctx = await contextAs(browser, baseURL, "member");
  const member = await ctx.newPage();
  try {
    await member.goto("/");
    await expect(videoCard(member, "Kiln fire").first()).toBeVisible();
    // Other channels are gone, and there is no YouTube search to turn on.
    await expect(videoCard(member, "Aurora Drift")).toHaveCount(0);
    await expect(member.getByRole("switch", { name: /YouTube/ })).toHaveCount(
      0
    );
  } finally {
    await ctx.close();
    // Lift it again for the other specs.
    await controls
      .getByRole("switch", { name: "Limit member to chosen channels" })
      .click();
    await expect(
      page.getByText("member can watch every channel again")
    ).toBeVisible();
  }
});

test("the controls say they are not on until the list is saved", async ({
  page,
}) => {
  await page.goto("/account");
  await page.getByRole("button", { name: "Edit member" }).click();
  const controls = page.getByRole("region", {
    name: "Parental controls for member",
  });
  const toggle = controls.getByRole("switch", {
    name: "Limit member to chosen channels",
  });
  const notYet = controls.getByText("Not on yet", { exact: false });
  const unsaved = controls.getByText("not saved yet", { exact: false });
  const save = controls.getByRole("button", { name: "Save allowed channels" });

  await expect(toggle).not.toBeChecked();
  await expect(notYet).toHaveCount(0);
  await toggle.click();
  await expect(notYet).toBeVisible();
  await controls.getByLabel("Kiln").check();
  await expect(notYet).toBeVisible();

  await save.click();
  await expect(page.getByText("member can watch 1 channel")).toBeVisible();
  await expect(notYet).toHaveCount(0);
  await expect(unsaved).toHaveCount(0);
  await expect(save).toBeDisabled();

  // A channel taken out counts only once it is saved, too.
  await controls.getByLabel("Kiln").uncheck();
  await expect(unsaved).toBeVisible();
  await expect(notYet).toHaveCount(0);
  await controls.getByLabel("Kiln").check();
  await expect(unsaved).toHaveCount(0);

  // Off counts at once; on again, the last choice is there, ready to save.
  await toggle.click();
  await expect(
    page.getByText("member can watch every channel again")
  ).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Edit member" }).click();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(notYet).toBeVisible();
  await expect(controls.getByLabel("Kiln")).toBeChecked();
  await expect(controls.getByText("1 chosen")).toBeVisible();
  await expect(save).toBeEnabled();
});
