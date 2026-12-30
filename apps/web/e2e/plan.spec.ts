import { readFileSync } from "node:fs";

import type { Page } from "@playwright/test";

import {
  expect, expectAccessible, expectNone, expectNothingStored, goTo, pdf, personalDetails, test,
  title,
} from "./app";

const plan = (page: Page) => page.getByRole("region", { name: /^Your plan/ });
const said = (page: Page) => page.locator("main > [role=status]");

/** With the keyboard alone: open the item, pick the term, press Enter. */
async function moveToFirst(page: Page, item: RegExp): Promise<string> {
  await page.getByRole("button", { name: item }).focus();
  await page.keyboard.press("Enter");
  const select = page.getByLabel("Move to");
  await expect(select).toBeFocused();
  await page.keyboard.press("Home");
  const term = await select.inputValue();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  return term;
}

test("a plan is built, edited, locked, rebuilt, saved and opened again", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("01_plain_student"));
  await expect(title(page, "Check your courses")).toBeVisible();
  await goTo(page, "Programs");
  await page.getByLabel("Search by name or college").fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();
  await goTo(page, "Plan");
  await expect(title(page, "Semester plan")).toBeFocused();
  await expect(page.getByText(/Meeting times and seats are not checked/)).toBeVisible();
  await expectAccessible(page);

  // Build
  const answered = page.waitForResponse("**/api/v1/plan");
  await page.getByRole("button", { name: "Build my plan" }).click();
  await expect(page.getByRole("progressbar", { name: "Building your plan" })).toBeVisible();
  const response = await answered;
  expect(response.headers()["cache-control"]).toBe("no-store");
  await expect(page.getByRole("heading", { name: /^Your plan \d+ hours in \d+ terms/ }))
    .toBeFocused();
  await expect(said(page)).toContainText("Your plan is ready");
  await expect(page.getByText("This plan works once you settle a few points", { exact: true })).toBeVisible();
  await expectAccessible(page);

  // Move, and see the problem on the item
  const first = await moveToFirst(page, /^Change CSCE 492/);
  const moved = page.getByRole("button", { name: `Change CSCE 492, ${first}` });
  await expect(moved).toBeFocused();
  const card = page.getByRole("listitem").filter({ has: moved });
  await expect(card.getByText(/^Missing prerequisite: .*CSCE 490/)).toBeVisible();
  await expect(said(page)).toContainText(`Moved CSCE 492 to ${first}. Missing prerequisite`);
  await expect(page.getByText("This plan needs changes", { exact: true })).toBeVisible();
  await expectAccessible(page);

  // Lock, and rebuild around the lock
  const locks = page.getByRole("button", { name: /^Lock CSCE (?!492)/ });
  const locked = (await locks.last().innerText()).replace(/\s+/g, " ").trim();
  await locks.last().click();
  await page.getByRole("button", { name: "Rebuild around my lock" }).click();
  await expect(said(page)).toContainText("Your plan is ready");
  await expect(page.getByRole("button", { name: locked, exact: true }))
    .toHaveAttribute("aria-pressed", "true");
  await expect(page.getByText("This plan works once you settle a few points", { exact: true })).toBeVisible();

  // Lock a whole term, and rebuild around it
  const terms = plan(page).getByRole("region", { name: /^(Fall|Spring) \d{4}/ });
  const held = terms.nth(1).getByRole("button", { name: /^Change / });
  const kept = await held.allInnerTexts();
  await terms.nth(1).getByRole("button", { name: /^Lock term/ }).click();
  await expect(said(page)).toContainText("Rebuilding leaves it as it is.");
  await expectAccessible(page);
  await page.getByRole("button", { name: "Rebuild around my 2 locks" }).click();
  await expect(said(page)).toContainText("Your plan is ready");
  expect((await held.allInnerTexts()).sort()).toEqual(kept.sort());

  // Fill an open choice with a suggestion
  await expect(page.getByText("Choose 3 hours for Core AIU.")).toBeVisible();
  await page.getByRole("button", { name: /^Change Core AIU/ }).click();
  await expectAccessible(page);
  const suggestion = page.getByRole("group", { name: "Some courses that fit" })
    .getByRole("button").first();
  const course = await suggestion.innerText();
  await suggestion.click();
  await page.getByRole("button", { name: "Use this course" }).click();
  await expect(page.getByRole("button", { name: new RegExp(`^Change ${course}`) })).toBeFocused();
  await expect(page.getByText("Choose 3 hours for Core AIU.")).toHaveCount(0);

  // Save, clear and open again
  const items = plan(page).getByRole("button", { name: /^Change / });
  const before = await items.allInnerTexts();
  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Save to a file" }).click();
  const saved = readFileSync(await (await downloading).path(), "utf8");
  expectNone(saved, personalDetails("01_plain_student"));
  await page.getByRole("button", { name: "Start over" }).click();
  await page.getByRole("button", { name: "Clear everything" }).click();
  await expect(title(page, "See what is left in your degree")).toBeFocused();
  await page.getByLabel("Open a saved file").setInputFiles({
    name: "plan.json", mimeType: "application/json", buffer: Buffer.from(saved),
  });
  await expect(title(page, "Check your courses")).toBeVisible();
  await goTo(page, "Plan");
  await expect(page.getByText("This plan works once you settle a few points", { exact: true })).toBeVisible();
  expect(await items.allInnerTexts()).toEqual(before);
  await expect(page.getByRole("button", { name: locked, exact: true }))
    .toHaveAttribute("aria-pressed", "true");
  await expectNothingStored(page);
});

test("settings that cannot work say why, and building can be cancelled", async ({ page }) => {
  await page.goto("/");
  await goTo(page, "Programs");
  await page.getByLabel("Search by name or college").fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();
  await goTo(page, "Plan");
  await page.getByRole("button", { name: "Build my plan" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("button", { name: "Build my plan" })).toBeFocused();
  await expect(plan(page)).toHaveCount(0);

  await page.getByLabel("Most terms").selectOption("2");
  await page.getByRole("button", { name: "Build my plan" }).click();
  const alert = page.getByRole("main").getByRole("alert");
  await expect(alert).toContainText("No plan fits these settings");
  await expect(alert).toContainText("Allow more terms.");
  await expectAccessible(page);
});
