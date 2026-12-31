import { readFileSync } from "node:fs";

import {
  expect, expectAccessible, expectNone, expectNothingStored, goTo, pdf, personalDetails, test,
  title,
} from "./app";

test("from a transcript to the prerequisite graph", async ({ page }, info) => {
  const phone = info.project.name === "phone";
  const details = personalDetails("01_plain_student");
  await page.goto("/");
  await expect(title(page, "See what is left in your degree")).toBeVisible();
  await expectAccessible(page);

  // Upload
  const parsed = page.waitForResponse("**/api/v1/transcripts/parse");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("01_plain_student"));
  const response = await parsed;
  expect(response.headers()["cache-control"]).toBe("no-store");
  expectNone(await response.text(), details);

  // Review
  await expect(title(page, "Check your courses")).toBeFocused();
  expectNone(await page.content(), details);
  await expect(page.getByRole("row", { name: /^GPA 2\.45 2\.45/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /^Hours earned 28 28/ })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: /^Edit CSCE 145/ }).click();
  await expect(page.getByLabel("Course code")).toBeFocused();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("button", { name: /^Edit CSCE 145/ })).toBeFocused();

  // Programs
  await page.getByRole("button", { name: "Next: choose your programs" }).click();
  await expect(title(page, "Choose your programs")).toBeFocused();
  const search = page.getByLabel("Search by name or college");
  await search.fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();
  await search.fill("data science");
  await page.getByRole("checkbox", { name: /^Data Science Minor/ }).check();
  await expectAccessible(page);

  // Audit
  await page.getByRole("button", { name: "Run the audit" }).click();
  await expect(title(page, "Degree audit")).toBeFocused();
  await expect(page.getByRole("heading", { level: 2, name: /^Computer Science/ })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: /^Data Science/ })).toBeVisible();
  await expect(page.getByText("Automatically imported, check with your advisor").first())
    .toBeVisible();
  await expect(page.getByText("Verify with your advisor").first()).toBeVisible();
  await expectAccessible(page);

  // Graph
  await goTo(page, "Graph");
  await expect(page.getByText(/^Showing (\d+) of \1 courses$/)).toBeVisible();
  const view = page.getByRole("group", { name: "View" });
  if (phone) {
    await expect(page.getByRole("table")).toBeVisible();
    await expectAccessible(page);
    await view.getByRole("button", { name: "Graph" }).click();
  }
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  await expectAccessible(page);
  const course = page.locator('.react-flow__node[data-id="CSCE 146"]');
  await course.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 2, name: "CSCE 146" })).toBeFocused();
  await expect(course).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("complementary").getByRole("button", { name: "CSCE 240" }))
    .toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Close details" }).click();
  await expect(course).toBeFocused();

  // The table holds every course of the drawing.
  const drawn = await page.locator(".react-flow__node").evaluateAll((nodes) =>
    nodes.map((node) => (node as HTMLElement).dataset.id));
  await view.getByRole("button", { name: "Table" }).click();
  const listed = await page.locator(".graph-table tbody button").allTextContents();
  expect(listed.sort()).toEqual(drawn.sort());
  await expectAccessible(page);
  await expectNothingStored(page);
});

test("each course of the drawing is in sight when it has the focus", async ({ page }) => {
  await page.goto("/");
  await goTo(page, "Programs");
  await page.getByLabel("Search by name or college").fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();
  await goTo(page, "Graph");
  const view = page.getByRole("group", { name: "View" });
  await view.getByRole("button", { name: "Graph" }).click();
  await expect(page.locator(".react-flow__node").first()).toBeVisible();
  const total = await page.locator(".react-flow__node").count();
  expect(total).toBeGreaterThan(50);
  const zoomIn = page.getByRole("button", { name: "Zoom In" });
  for (const zoom of ["readable", "largest"]) {
    if (zoom === "largest") {
      while (await zoomIn.isEnabled()) await zoomIn.click();
    }
    await view.getByRole("button", { name: "Table" }).focus();
    for (let count = 0; count < total; count += 1) {
      await page.keyboard.press("Tab");
      const course = page.locator(".react-flow__node:focus");
      await expect(course).toBeInViewport({ ratio: 0.99 });
      // Nothing covers any part of it, such as the zoom buttons or the edge of the drawing.
      await expect.poll(() => course.evaluate((node) => {
        const box = node.getBoundingClientRect();
        const inset = 6;
        for (const x of [box.left + inset, box.left + box.width / 2, box.right - inset]) {
          for (const y of [box.top + inset, box.top + box.height / 2, box.bottom - inset]) {
            const top = document.elementFromPoint(x, y);
            if (!node.contains(top)) return `under ${top?.outerHTML.slice(0, 200)}`;
          }
        }
        return "in sight";
      }), { message: `${zoom} zoom, course ${count + 1}` }).toBe("in sight");
    }
  }
});

test("an unknown grade is settled in the review", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("05_transfer_unrecognised_grade"));
  await expect(title(page, "Check your courses")).toBeVisible();
  const earned = page.getByRole("row", { name: /^Hours earned/ }).getByRole("cell").first();
  await expect(earned).toHaveText("7");
  await expectAccessible(page);
  await page.getByLabel("What does EX stand for?").selectOption("TC");
  await page.getByRole("button", { name: "Confirm TC" }).click();
  await expect(earned).toHaveText("10");
  await expect(page.getByText("Needs your answer")).toHaveCount(0);
});

test("totals that differ from the transcript are pointed out", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("13_printed_gpa_mismatch"));
  await expect(page.getByText("These totals do not match your transcript")).toBeVisible();
  await expect(page.getByText("Differs").first()).toBeVisible();
  await expectAccessible(page);
});

test("a refused file leads to entry by hand", async ({ page }) => {
  await page.goto("/");
  const choose = page.getByLabel("Choose a PDF");
  await choose.setInputFiles(pdf("14_not_a_transcript_bank_letter"));
  await expect(page.getByRole("alert").filter({ hasText: "does not look like" })).toBeVisible();
  await expectAccessible(page);
  await choose.setInputFiles({
    name: "notes.pdf", mimeType: "application/pdf", buffer: Buffer.from("Not a PDF at all"),
  });
  await expect(page.getByRole("alert").filter({ hasText: "not a PDF" })).toBeVisible();

  await page.getByRole("button", { name: "Enter courses by hand" }).click();
  await expect(title(page, "Check your courses")).toBeFocused();
  // From here on with the keyboard alone.
  const press = async (name: string | RegExp) => {
    await page.getByRole("button", { name }).focus();
    await page.keyboard.press("Enter");
  };
  await press("Add a course");
  await expect(page.getByLabel("Course code")).toBeFocused();
  await page.keyboard.type("csce 145");
  await press("Fill in title and hours");
  await expect(page.getByLabel("Title (optional)")).not.toHaveValue("");
  await expect(page.getByLabel("Credit hours")).toHaveValue("4");
  await page.getByLabel("Grade", { exact: true }).selectOption("A");
  await page.getByLabel("Term").selectOption("Fall");
  await page.getByLabel("Year").focus();
  await page.keyboard.type("2025");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Add a course" })).toBeFocused();
  await expect(page.getByRole("button", { name: /^Edit CSCE 145/ })).toBeVisible();

  await press("Next: choose your programs");
  await page.getByLabel("Search by name or college").fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).focus();
  await page.keyboard.press("Space");
  await press("Run the audit");
  await expect(page.getByRole("button", { name: "CSCE 145" }).first()).toBeVisible();
  await goTo(page, "Graph");
  await page.getByRole("group", { name: "View" }).getByRole("button", { name: "Table" }).click();
  await expect(page.getByRole("row", { name: /^CSCE 145/ })).toContainText("Completed");
  await expect(page.getByRole("row", { name: /^CSCE 146/ }))
    .toContainText("CSCE 145 (C or better) or CSCE 106 (C or better) Met");
});

test("work is saved to a file, cleared and opened again", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("02_ap_credit_cr"));
  await expect(title(page, "Check your courses")).toBeVisible();
  const rows = page.getByRole("button", { name: /^Edit / });
  const count = await rows.count();
  expect(count).toBeGreaterThan(0);
  await goTo(page, "Programs");
  await page.getByLabel("Search by name or college").fill("computer science");
  await page.getByRole("checkbox", { name: "Computer Science, B.S.C.S.", exact: true }).check();

  const downloading = page.waitForEvent("download");
  await page.getByRole("button", { name: "Save to a file" }).click();
  const file = await (await downloading).path();
  const saved = readFileSync(file, "utf8");
  expect(JSON.parse(saved).records).toHaveLength(count);
  expectNone(saved, personalDetails("02_ap_credit_cr"));

  await page.getByRole("button", { name: "Start over" }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: "Clear everything" }).click();
  await expect(title(page, "See what is left in your degree")).toBeFocused();
  await goTo(page, "Review");
  await expect(rows).toHaveCount(0);
  await goTo(page, "Upload");

  await page.getByLabel("Open a saved file").setInputFiles({
    name: "plan.json", mimeType: "application/json", buffer: Buffer.from(saved),
  });
  await expect(rows).toHaveCount(count);
  await goTo(page, "Programs");
  await expect(page.getByRole("button", { name: /^Remove Computer Science/ })).toBeVisible();
  await expectNothingStored(page);
});

test("Back returns to the last step, and leaving unsaved work asks first", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Choose a PDF").setInputFiles(pdf("01_plain_student"));
  await expect(title(page, "Check your courses")).toBeVisible();
  await goTo(page, "Programs");
  await expect(title(page, "Choose your programs")).toBeFocused();
  await page.goBack();
  await expect(title(page, "Check your courses")).toBeFocused();
  await expect(page.getByRole("button", { name: /^Edit CSCE 145/ })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe("/");

  const asked = page.waitForEvent("dialog");
  // Never settles once the dialog is dismissed, because the page stays.
  void page.reload().catch(() => undefined);
  const dialog = await asked;
  expect(dialog.type()).toBe("beforeunload");
  await dialog.dismiss();
  await expect(page.getByRole("button", { name: /^Edit CSCE 145/ })).toBeVisible();
});
