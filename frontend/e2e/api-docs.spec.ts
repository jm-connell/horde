import { expect, test } from "./fixtures";

test("the API reference shows, from Horde's own files, and sends requests", async ({
  page,
  baseURL,
}) => {
  const elsewhere: string[] = [];
  page.on("request", (r) => {
    if (/^http/.test(r.url()) && !r.url().startsWith(baseURL!))
      elsewhere.push(r.url());
  });
  await page.goto("/docs/");
  await expect(page).toHaveURL(/\/docs$/);
  await expect(page.getByRole("heading", { name: /^Horde/ })).toBeVisible();

  // A change, which the server takes from its own pages only.
  const operation = "scan_import_folder_api_review_scan_post";
  await page.goto(`/docs#/review/${operation}`);
  await page.reload();
  const scan = page.locator(`#operations-review-${operation}`);
  await scan.getByRole("button", { name: "Try it out" }).click();
  await scan.getByRole("button", { name: "Execute" }).click();
  await expect(scan.locator(".live-responses-table")).toContainText("requeued");
  expect(elsewhere).toEqual([]);
});

test("the service worker leaves the API reference out of its downloads", async ({
  page,
}) => {
  const worker = await page.request.get("/sw.js");
  expect(await worker.text()).not.toMatch(/swagger|"\/docs\//);
});
