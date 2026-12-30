import { readFileSync } from "node:fs";
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";

/** Every test fails on a blocked style or script, a page error or an unexpected console error. */
export const test = base.extend<{ problems: string[] }>({
  problems: [async ({ page }, use) => {
    const problems: string[] = [];
    await page.exposeFunction("reportViolation", (text: string) => problems.push(text));
    await page.addInitScript(() => {
      document.addEventListener("securitypolicyviolation", (event) => {
        const report = (window as unknown as { reportViolation: (text: string) => void });
        report.reportViolation(`CSP blocked ${event.effectiveDirective} ${event.blockedURI}`);
      });
    });
    page.on("pageerror", (error) => problems.push(error.message));
    page.on("console", (message) => {
      // Chromium logs each refused upload. The tests assert those answers themselves.
      if (message.type() === "error" && !message.text().startsWith("Failed to load resource")) {
        problems.push(message.text());
      }
    });
    await use(problems);
    expect(problems).toEqual([]);
  }, { auto: true }],
});

export { expect };

export const pdf = (name: string) => path.resolve("e2e/pdf", `${name}.pdf`);

/** What the made-up transcript prints about its student. None of it may reach the page. */
export function personalDetails(name: string): string[] {
  const file = path.resolve("../api/tests/fixtures/transcripts", `${name}.json`);
  const { lines } = JSON.parse(readFileSync(file, "utf8")) as { lines: unknown[] };
  const found = lines.flatMap((line) =>
    typeof line === "string"
      ? /^(?:Student Name|Student ID|Birth Date|Address): (.+)$/.exec(line)?.[1] ?? [] : []);
  expect(found.length).toBeGreaterThan(0);
  return found;
}

export function expectNone(text: string, details: readonly string[]): void {
  expect(details.filter((detail) => text.includes(detail))).toEqual([]);
}

export const title = (page: Page, name: string) =>
  page.getByRole("heading", { level: 1, name });

export const goTo = (page: Page, step: string) =>
  page.getByRole("navigation", { name: "Steps" }).getByRole("button", { name: step }).click();

/** WCAG 2.2 AA rules in both color schemes, and no sideways scrolling. */
export async function expectAccessible(page: Page): Promise<void> {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    const { violations } = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
    expect(violations.map(({ id, nodes }) =>
      `${colorScheme}: ${id}: ${nodes.map((node) => node.html.slice(0, 160)).join(" | ")}`,
    )).toEqual([]);
  }
  await page.emulateMedia({ colorScheme: "light" });
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
    .toBeLessThanOrEqual(0);
}

export async function expectNothingStored(page: Page): Promise<void> {
  expect(await page.evaluate(async () => [
    localStorage.length, sessionStorage.length, document.cookie, location.search, location.hash,
    (await indexedDB.databases()).length, (await caches.keys()).length,
  ])).toEqual([0, 0, "", "", "", 0, 0]);
}
