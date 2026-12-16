import { expect, test } from "@playwright/test";

test("register, persist session across reload, add source with preview, run now, and view digest", async ({
  page,
}) => {
  const uniqueEmail = `e2e_${Date.now()}@example.com`;
  await page.goto("/");

  // 0a. Theme toggle switches between dark and light cleanly (CSS + class + computed bg)
  await expect(page.locator("html")).toHaveClass(/dark/);
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(9, 11, 16)");

  await page.getByRole("button", { name: /switch to light mode/i }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(247, 244, 236)");

  await page.getByRole("button", { name: /switch to dark mode/i }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);

  // 0. Invalid credentials show readable message (never [object Object])
  await page.getByLabel("Email").fill("nobody@example.com");
  await page.getByLabel("Password").fill("Password123!");
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page.getByRole("alert")).toContainText(/invalid email or password/i);
  await expect(page.getByRole("alert")).not.toContainText("[object Object]");

  // 1. Register
  await page.getByRole("button", { name: /need an account\? register/i }).click();
  await page.getByLabel("Email").fill(uniqueEmail);
  await page.getByLabel("Password").fill("Password123!");
  await page.getByRole("button", { name: /create account/i }).click();

  await expect(page.getByText(uniqueEmail)).toBeVisible();

  // 1b. Browser reload keeps user signed in via Path=/ refresh cookie
  await page.reload();
  await expect(page.getByText(uniqueEmail)).toBeVisible();

  // 2. Add source via preview -> confirm
  await page.getByLabel(/website or feed url/i).fill("https://e2e-news.example.com/");
  await page.getByRole("button", { name: /preview feed/i }).click();
  await expect(page.getByText(/python 3\.12 improves error messages/i)).toBeVisible();

  await page.getByRole("button", { name: /confirm & add/i }).click();
  await expect(page.getByText(/your sources \(1\)/i)).toBeVisible();

  // 3. Run Now -> digest appears with summarized item
  await page.getByRole("button", { name: /run digest now/i }).click();
  await expect(page.getByText(/python 3\.12 speeds up loops/i).first()).toBeVisible();
  await expect(page.getByText(/ai-generated summary/i).first()).toBeVisible();

  // 3b. Active digest card & header icon have crisp dark surface in dark mode and light surface in light mode
  const activeDigestBtn = page.locator("button", { hasText: "Digest #1" }).first();
  await expect(activeDigestBtn).toHaveCSS("background-color", "rgb(33, 27, 19)");
  await expect(page.locator("header span").first()).toHaveCSS("background-color", "rgb(36, 28, 16)");
  if (process.env.E2E_SCREENSHOT_DIR) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOT_DIR}/ui-dark.png`, fullPage: false });
  }

  await page.getByRole("button", { name: /switch to light mode/i }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);
  await expect(activeDigestBtn).toHaveCSS("background-color", "rgb(254, 243, 199)");
  await expect(page.locator("header span").first()).toHaveCSS("background-color", "rgb(254, 243, 199)");
  if (process.env.E2E_SCREENSHOT_DIR) {
    await page.screenshot({ path: `${process.env.E2E_SCREENSHOT_DIR}/ui-light.png`, fullPage: false });
  }
  await page.getByRole("button", { name: /switch to dark mode/i }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);

  // 4. Duration roll-up buttons work in Digests tab
  await page.getByRole("button", { name: /2 days/i }).click();
  await expect(page.getByText(/\(2 Days\)/i).first()).toBeVisible();

  // 5. Quality Dashboard tab renders KPIs & Recharts panels
  await page.getByRole("button", { name: /^quality$/i }).click();
  await expect(page.getByText(/summary faithfulness over digests/i)).toBeVisible();
  await expect(page.getByText(/tracked llm spend/i)).toBeVisible();

  // 6. Configure Daily Timing, Duration, and Account Management in Settings tab
  await page.getByRole("button", { name: /^settings$/i }).click();
  await page.getByLabel(/daily digest time/i).fill("08:00");
  await page.getByLabel(/daily news feed duration/i).selectOption("24");
  await page.getByRole("button", { name: /save settings/i }).click();
  await expect(page.getByText(/settings saved\./i)).toBeVisible();
  await expect(page.getByText(/automated daily run active for 08:00 \(Asia\/Kolkata\)/i)).toBeVisible();
});
