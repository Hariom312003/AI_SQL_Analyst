import { expect, test } from "@playwright/test";
import path from "node:path";

const shot = (name: string) => (process.env.SCREENSHOTS ? path.join(process.env.SCREENSHOTS, `${name}.png`) : null);

test("register, upload, ask, chart, download, invite", async ({ page, browser }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const email = `owner${Date.now()}@example.com`;

  await page.goto("/register");
  await page.getByLabel("Business name").fill("Gupta Stores");
  await page.getByLabel("Your name").fill("Owner");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/^Password/).fill("correct-horse-battery");
  await page.getByRole("button", { name: "Create workspace" }).click();
  await page.waitForURL(/\/app\/datasets/);

  await page.getByLabel("File").setInputFiles(path.join(__dirname, "../../examples/orders_demo.csv"));
  await page.getByRole("button", { name: "Upload" }).click();
  await expect(page.getByRole("cell", { name: "ready" })).toBeVisible({ timeout: 30_000 });

  await page.getByRole("link", { name: "AI Analyst" }).click();
  await page.getByLabel("Question").fill("total total_price by category");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByTestId("explanation")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId("chart").locator("svg").first()).toBeVisible();
  if (shot("chat")) await page.screenshot({ path: shot("chat")!, fullPage: true });

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download PDF" }).click();
  expect((await download).suggestedFilename()).toBe("report.pdf");

  await page.getByLabel("Question").fill("share of total total_price by category");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.locator(".recharts-pie-sector").first()).toBeVisible({ timeout: 30_000 });

  // A reload keeps the session (refresh cookie) and the history.
  await page.reload();
  await expect(page.getByRole("button", { name: "total total_price by category" })).toBeVisible();

  await page.getByRole("link", { name: "Dashboard" }).click();
  await expect(page.getByText("Questions asked")).toBeVisible();
  if (shot("dashboard")) await page.screenshot({ path: shot("dashboard")!, fullPage: true });
  await page.getByRole("link", { name: "Analytics" }).click();
  await expect(page.getByTestId("chart").first()).toBeVisible();
  await page.getByRole("link", { name: "Reports" }).click();
  await expect(page.getByRole("cell", { name: "total total_price by category", exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Team" }).click();
  await page.getByLabel("Email", { exact: true }).fill(`viewer${Date.now()}@example.com`);
  await page.getByLabel("Role", { exact: true }).selectOption("viewer");
  await page.getByRole("button", { name: "Invite" }).click();
  const link = await page.locator("code").innerText();

  const phone = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const guest = await phone.newPage();
  await guest.goto(link);
  await guest.getByLabel("Your name").fill("Viewer");
  await guest.getByLabel(/Password/).fill("another-long-password");
  await guest.getByRole("button", { name: "Join" }).click();
  await guest.waitForURL(/\/app$/);
  await guest.getByRole("button", { name: "Menu" }).click();
  await expect(guest.getByRole("link", { name: "AI Analyst" })).toHaveCount(0);
  const overflow = await guest.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await phone.close();

  await page.getByRole("button", { name: "Sign out" }).click();
  await page.waitForURL(/\/login/);
  await page.getByRole("link", { name: "Forgot your password?" }).click();
  await expect(page.getByText("Email is not set up on this server.")).toBeVisible();
  expect(errors).toEqual([]);
});
