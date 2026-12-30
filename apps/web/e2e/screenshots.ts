import path from "node:path";

import type { Locator } from "@playwright/test";

import { expect, expectNone, goTo, pdf, personalDetails, test, title } from "./app";

/** Every picture shows an invented student from the synthetic transcripts. */
const STUDENT = "01_plain_student";

test("README screenshots", async ({ page }, info) => {
  const details = personalDetails(STUDENT);
  const shot = async (name: string) => {
    expectNone(await page.locator("body").innerText(), details);
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.screenshot({
      path: path.resolve("../../docs/images", `${info.project.name}-${name}.png`),
      animations: "disabled",
    });
  };

  const top = (locator: Locator) =>
    locator.evaluate((node) => node.scrollIntoView({ block: "start" }));
  const laptop = info.project.name === "laptop";

  await page.goto("/");
  if (laptop) await shot("upload");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf(STUDENT));
  await expect(title(page, "Check your courses")).toBeFocused();

  await goTo(page, "Programs");
  const search = page.getByLabel("Search by name or college");
  await search.fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();
  await search.fill("data science");
  await page.getByRole("checkbox", { name: /^Data Science Minor/ }).check();
  await page.getByRole("button", { name: "Run the audit" }).click();
  const audit = page.getByRole("heading", { level: 2, name: /^Computer Science/ });
  await expect(audit).toBeVisible();
  await top(audit);
  await shot("audit");

  if (laptop) {
    await goTo(page, "Graph");
    await expect(page.getByText(/^Showing (\d+) of \1 courses$/)).toBeVisible();
    const course = page.locator('.react-flow__node[data-id="CSCE 146"]');
    await course.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: "CSCE 146" })).toBeVisible();
    await top(page.getByRole("group", { name: "View" }));
    await shot("graph");
  }

  await goTo(page, "Plan");
  await page.getByRole("button", { name: "Build my plan" }).click();
  const plan = page.getByRole("heading", { name: /^Your plan \d+ hours/ });
  await expect(plan).toBeFocused({ timeout: 30_000 });
  await top(laptop ? page.getByRole("region", { name: /^Spring 2027/ }) : plan);
  await shot("plan");
});
