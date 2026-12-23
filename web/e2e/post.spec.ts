import { expect, test, type Page } from "@playwright/test";

const PHOTO = "public/samples/chair.jpg";

async function logIn(page: Page) {
  await page.goto("/login");
  await page.getByLabel("Email").fill("ada@umd.edu");
  await page.getByLabel("Password").fill("correct horse");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("button", { name: "Log out" })).toBeVisible();
}

test("log in, post an item, find it by photo", async ({ page }) => {
  await logIn(page);
  await page.getByRole("link", { name: "Sell" }).click();
  await page.getByLabel("Title").fill("Desk <script>alert(1)</script> chair");
  await page.getByLabel("Price ($)").fill("19.99");
  await page.getByLabel(/^Photos/).setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Post listing" }).click();

  await expect(page.getByRole("heading", { name: /Desk <script>/ })).toBeVisible();
  // the worker has embedded the photo, and the page noticed without a reload
  await expect(page.getByText("Ready for visual search.")).toBeVisible();

  await page.getByRole("link", { name: "Search", exact: true }).click();
  await page.getByLabel("Photo to search with").setInputFiles(PHOTO);
  await page.getByRole("button", { name: "Find similar items" }).click();

  const forSale = page.getByRole("link", { name: /Desk <script>/ });
  await expect(forSale).toContainText("$19.99");
  await expect(forSale).toContainText("100.0% match");
  // the photo comes from the API's origin
  await expect(forSale.getByRole("img")).toHaveJSProperty("complete", true);
  expect(await forSale.getByRole("img").evaluate((i: HTMLImageElement) => i.naturalWidth))
    .toBeGreaterThan(0);
  await expect(page.getByRole("heading", { name: "Catalog red item" })).toBeVisible();

  // a reload of a deep link is served the app, and stays logged in
  await forSale.click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Mark as sold" })).toBeVisible();
});

/** Press Tab until the element has focus, as someone without a mouse would. */
async function tabTo(page: Page, name: string) {
  const target = page.getByRole("button", { name, exact: true });
  for (let i = 0; i < 30; i++) {
    await page.keyboard.press("Tab");
    if (await target.evaluate((el) => el === document.activeElement)) return;
  }
  throw new Error(`could not reach "${name}" with Tab`);
}

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test.describe("on a phone-width screen", () => {
  test.use({ viewport: { width: 360, height: 740 } });

  test("search works with the keyboard alone", async ({ page }) => {
    await page.goto("/search");
    await tabTo(page, "Choose photo");
    const chooser = page.waitForEvent("filechooser");
    await page.keyboard.press("Enter");
    await (await chooser).setFiles(PHOTO);
    await tabTo(page, "Find similar items");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { name: "Catalog red item" })).toBeVisible();
    expect(await overflow(page)).toBe(0);
  });

  test("no page scrolls sideways", async ({ page }) => {
    await logIn(page);
    for (const path of ["/", "/listings", "/listings/new", "/account", "/my-listings"]) {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      expect(await overflow(page), path).toBe(0);
    }
  });
});
