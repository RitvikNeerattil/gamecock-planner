import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";

import type { AuditRequest } from "./api/types";
import {
  YEAR, auditResult, failure, graphNode, meta, node, openApp, program, programAudit, record, savedFile,
  transcript, type Routes,
} from "./testing";

type User = ReturnType<typeof openApp>["user"];

const pdf = () => new File(["%PDF-1.7"], "Example McFictional.pdf", { type: "application/pdf" });
const button = (name: string | RegExp) => screen.getByRole("button", { name });
const step = (name: string) =>
  within(screen.getByRole("navigation", { name: "Steps" })).getByRole("button", { name });
const title = (name: string) => screen.findByRole("heading", { level: 1, name });

async function openSaved(user: User, change: object = {}) {
  await user.upload(screen.getByLabelText("Open a saved file"), savedFile(change));
  await title("Check your courses");
}

function bodies(api: ReturnType<typeof openApp>["api"], path: string): AuditRequest[] {
  return api.mock.calls.filter(([url]) => url === path)
    .map(([, init]) => JSON.parse(init!.body as string));
}

describe("shell", () => {
  test("has the landmarks, a skip link and the unofficial notice", () => {
    openApp();
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("link", { name: "Skip to main content" }))
      .toHaveAttribute("href", `#${main.id}`);
    expect(screen.getByRole("banner")).toHaveTextContent("Not affiliated with the University");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("verify your plans");
    expect(step("Upload")).toHaveAttribute("aria-current", "step");
    expect(step("Plan")).toBeEnabled();
  });

  test("changing steps moves focus, sets the title, and Back returns", async () => {
    const { user } = openApp();
    await user.click(step("Audit"));
    const heading = await title("Degree audit");
    expect(heading).toHaveFocus();
    expect(document.title).toBe("Audit — Gamecock Planner");
    window.dispatchEvent(new PopStateEvent("popstate", { state: null }));
    expect(await title("See what is left in your degree")).toHaveFocus();
  });

  test("warns before leaving only while there is unsaved work", async () => {
    const { user } = openApp();
    const leave = () => {
      const event = new Event("beforeunload", { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leave()).toBe(false);
    await openSaved(user);
    expect(leave()).toBe(false);
    await user.click(button(/^Edit CSCE 145/));
    await user.click(button("Remove course"));
    await user.click(button("Undo"));
    expect(leave()).toBe(true);
  });

  test("starting over asks first, then clears everything", async () => {
    const { user } = openApp();
    await openSaved(user);
    await user.click(button("Start over"));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Keep my work" }));
    expect(screen.getByText("CSCE 145")).toBeVisible();
    await user.click(button("Start over"));
    await user.click(button("Clear everything"));
    await title("See what is left in your degree");
    await user.click(step("Review"));
    expect(screen.queryByText("CSCE 145")).toBeNull();
    expect([localStorage.length, sessionStorage.length, document.cookie]).toEqual([0, 0, ""]);
  });
});

describe("upload", () => {
  test("sends the PDF without its file name and goes on to the review", async () => {
    const { api, user } = openApp({ parse: transcript() });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    expect(await title("Check your courses")).toHaveFocus();
    const [, init] = api.mock.calls.find(([url]) => String(url).endsWith("/parse"))!;
    const sent = (init!.body as FormData).get("file") as File;
    expect([sent.name, sent.type, init!.cache]).toEqual([
      "transcript.pdf", "application/pdf", "no-store",
    ]);
    expect(screen.getByText(/We read 1 courses?\./)).toBeVisible();
  });

  test.each([
    [400, "not-a-pdf", "not a PDF"], [400, "too-large", "too large"],
    [422, "encrypted", "password"], [422, "image-only", "scan or photo"],
    [422, "not-a-transcript", "does not look like"], [422, "timed-out", "took too long"],
    [422, "invalid-pdf", "could not read"], [408, "upload-timed-out", "upload took too long"],
    [503, "parser-busy", "Too many"], [502, "api-unavailable", "not available"],
    [429, "too-many-requests", "from your network"],
    [500, "something-new", "could not read"],
  ])("%i %s has its own message", async (status, code, text) => {
    const { user } = openApp({ parse: failure(status, code) });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    expect(await screen.findByRole("alert")).toHaveTextContent(text);
    expect(button("Enter courses by hand")).toBeEnabled();
  });

  test("a file over the limit is refused without sending it", async () => {
    const { api, user } = openApp();
    const large = pdf();
    Object.defineProperty(large, "size", { value: 10 * 1024 * 1024 + 1 });
    await user.upload(screen.getByLabelText("Choose a PDF"), large);
    expect(await screen.findByRole("alert")).toHaveTextContent("10 MB");
    expect(api.mock.calls.some(([url]) => String(url).endsWith("/parse"))).toBe(false);
  });

  test("a busy reader can be tried again", async () => {
    let calls = 0;
    const { user } = openApp({
      parse: () => (++calls === 1 ? failure(503, "parser-busy") : transcript()),
    });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    await title("Check your courses");
  });

  test("cancelling keeps the keyboard at the upload", async () => {
    const { user } = openApp({
      parse: (init) => new Promise((_, reject) => {
        init.signal!.addEventListener("abort", () => reject(new Error("aborted")));
      }),
    });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    await user.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(await screen.findByLabelText("Choose a PDF")).toBeEnabled();
    expect(screen.getByRole("heading", { name: "Your unofficial transcript" })).toHaveFocus();
  });

  test("a file that is not ours is refused in plain words", async () => {
    const { user } = openApp();
    await user.upload(screen.getByLabelText("Open a saved file"),
      new File(["{}"], "other.json", { type: "application/json" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("not a file saved by");
  });
});

describe("review", () => {
  const unknown = record({
    id: "r2", code: "ART 101", hours: 3, grade: "EX", status: "unresolved", origin: "transfer",
  });

  test("confirming an unknown grade updates the totals at once", async () => {
    const { user } = openApp({ parse: transcript({
      records: [record(), unknown],
      printed: { earned: 7 },
      issues: [{
        severity: "warning", code: "unknown-grade", record_id: "r2", message: "Confirm this grade.",
      }],
    }) });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    await title("Check your courses");
    const earned = () => screen.getByRole("row", { name: /^Hours earned/ });
    expect(earned()).toHaveTextContent("Hours earned47Differs");
    expect(screen.getByText(/do not match your transcript/)).toBeVisible();
    await user.selectOptions(screen.getByLabelText("What does EX stand for?"), "TC");
    await user.click(button("Confirm TC"));
    expect(earned()).toHaveTextContent("Hours earned77");
    expect(screen.queryByText("Needs your answer")).toBeNull();
    expect(button(/^Edit ART 101/)).toHaveFocus();
  });

  test("a possible repeat is settled next to its row", async () => {
    const { user } = openApp();
    await openSaved(user, { records: [
      record({ grade: "D", term: "Fall 2024" }), record({ id: "r2" }),
    ] });
    expect(screen.getByText(/You also have CSCE 145 in Fall 2025/)).toBeVisible();
    await user.click(button("Count only the later one"));
    expect(screen.getByText(/Repeated later, earns no credit/)).toBeVisible();
    expect(screen.getByRole("row", { name: /^Hours earned/ })).toHaveTextContent("4");
  });

  test("lines we could not read are reported until checked", async () => {
    const { user } = openApp({ parse: transcript({ issues: [{
      severity: "warning", code: "invalid-hours", message: "Check a course with missing hours.",
    }] }) });
    await user.upload(screen.getByLabelText("Choose a PDF"), pdf());
    await title("Check your courses");
    expect(screen.getByText("Check a course with missing hours.")).toBeVisible();
    await user.click(button("I have checked this"));
    expect(screen.queryByText("Check a course with missing hours.")).toBeNull();
  });

  test("adds a course by hand, with errors tied to their fields", async () => {
    const { user } = openApp();
    await user.click(button("Enter courses by hand"));
    await user.click(button("Add a course"));
    const code = screen.getByLabelText("Course code");
    expect(code).toHaveFocus();
    await user.type(code, "computers");
    await user.type(screen.getByLabelText("Year"), "25");
    await user.click(button("Add course"));
    await waitFor(() => expect(code).toHaveFocus());
    expect(code).toBeInvalid();
    expect(code).toHaveAccessibleDescription(/such as CSCE 145/);
    expect(screen.getByLabelText("Grade")).toHaveAccessibleDescription(/Choose a grade/);
    expect(screen.getByLabelText("Year")).toHaveAccessibleDescription(/four-digit/);

    await user.clear(code);
    await user.type(code, "csce146");
    await user.click(button("Fill in title and hours"));
    await waitFor(() =>
      expect(screen.getByLabelText("Title (optional)")).toHaveValue("Title of CSCE 146"));
    await user.selectOptions(screen.getByLabelText("Grade"), "B+");
    await user.selectOptions(screen.getByLabelText("Term"), "Spring");
    await user.clear(screen.getByLabelText("Year"));
    await user.type(screen.getByLabelText("Year"), "2026");
    await user.click(button("Add course"));
    expect(screen.getByRole("row", { name: /CSCE 146.*Spring 2026 3 B\+/ })).toBeVisible();
    expect(button("Add a course")).toHaveFocus();
  });

  test("editing to in progress moves the row, and removing can be undone", async () => {
    const { user } = openApp();
    await openSaved(user);
    await user.click(button(/^Edit CSCE 145/));
    await user.selectOptions(screen.getByLabelText("Grade"), "In progress");
    await user.click(button("Save changes"));
    expect(within(screen.getByRole("region", { name: "In progress" }))
      .getByText("CSCE 145")).toBeVisible();
    expect(button(/^Edit CSCE 145/)).toHaveFocus();
    await user.click(button(/^Edit CSCE 145/));
    await user.click(button("Remove course"));
    expect(button("Undo")).toHaveFocus();
    await user.click(button("Undo"));
    expect(button(/^Edit CSCE 145/)).toHaveFocus();
  });
});

describe("programs", () => {
  const programs = [
    program("alpha", { title: "Alpha, B.S." }),
    program("beta", { title: "Beta Minor", kind: "minor", excluded_with: ["alpha"] }),
    program("gamma", { title: "Gamma, B.A.", trust: "not_yet" }),
  ];

  test("says when a year has only major maps", async () => {
    const { user } = openApp({
      programs, meta: { ...meta, catalog_years: ["2024-2025", YEAR] },
    });
    await user.click(step("Programs"));
    const year = await screen.findByLabelText("Catalog year");
    await waitFor(() => expect(year).toHaveValue(YEAR));
    expect(screen.queryByText(/comes from major maps only/)).not.toBeInTheDocument();
    await user.selectOptions(year, "2024-2025");
    expect(await screen.findByText("2024-2025 comes from major maps only")).toBeVisible();
  });

  test("search, unavailable programs and excluded combinations", async () => {
    const { user } = openApp({ programs });
    await user.click(step("Programs"));
    const alpha = await screen.findByRole("checkbox", { name: "Alpha, B.S." });
    const beta = screen.getByRole("checkbox", { name: "Beta Minor" });
    expect(screen.queryByRole("checkbox", { name: "Gamma, B.A." })).toBeNull();
    await user.click(alpha);
    expect(beta).toHaveAttribute("aria-disabled", "true");
    expect(beta).toHaveAccessibleDescription(/cannot be combined with: Alpha, B.S./);
    await user.click(beta);
    expect(beta).not.toBeChecked();

    await user.type(screen.getByLabelText("Search by name or college"), "gamma");
    expect(screen.getByText("Not available")).toBeVisible();
    expect(screen.getByRole("link", { name: /Bulletin page for Gamma/ }))
      .toHaveAttribute("href", "https://academicbulletins.sc.edu/gamma/");
    expect(screen.getByText("0 you can check, 1 not available yet")).toBeVisible();
    await user.click(button("Remove Alpha, B.S."));
    expect(screen.getByRole("heading", { name: "Your programs" })).toHaveFocus();
    expect(screen.queryByRole("button", { name: "Run the audit" })).toBeNull();
  });
});

describe("audit", () => {
  const path = (id: string) => node(id, {
    label: `Path ${id}`, children: [
      node(`${id}-1`, { type: "course", label: `AAAA ${id}1`, hours_required: 3 }),
      node(`${id}-2`, { type: "course", label: `AAAA ${id}2`, hours_required: 3 }),
    ],
  });
  const tree = (request: AuditRequest) => auditResult({
    warnings: ["Record r1: Superseded attempt. No degree credit applied."],
    unused: [{
      record_id: "r1", code: "CSCE 145", hours: 4, in_progress: false, counts_for_hours: true,
    }],
    programs: [programAudit({
      requirements: [
        node("options", { label: "Options", type: "any", hours_required: 6, children: [
          path("10"), path("20"),
          node("placement", {
            type: "attest", label: "Placement",
            remaining: "Did you place out of the language?",
            status: request.attested!.includes("alpha/placement") ? "complete" : "not_started",
          }),
        ], ...(request.attested!.includes("alpha/placement") && { status: "complete" as const }) }),
        node("manual", {
          type: "manual", label: "Portfolio", status: "needs_review",
          remaining: "Needs advisor review. The rule is printed as prose.",
        }),
      ],
      gpa: [{ label: "Institutional GPA", minimum: 2, actual: 3.5, met: true }],
      hours: [{ label: "Degree hours", required: 120, earned: 60, in_progress: 10, met: false }],
    })],
  });
  const routes: Routes = { audit: (init) => tree(JSON.parse(init.body as string)) };

  test("shows rules, what is left, advisor items, warnings, sources and the disclaimer", async () => {
    const { user } = openApp(routes);
    await openSaved(user);
    await user.click(step("Audit"));
    expect(await screen.findByRole("heading", { level: 2, name: "Alpha, B.S." })).toBeVisible();
    expect(screen.getByText("Verify with your advisor")).toBeVisible();
    expect(screen.getByText("December 29, 2026", { selector: "main > .notice time" })).toBeVisible();
    expect(screen.getByText("Automatically imported, check with your advisor")).toBeVisible();
    expect(screen.getByRole("row", { name: /Degree hours 60 ?\+ 10 in progress 120 Not met yet/ }))
      .toBeVisible();
    expect(screen.getByRole("row", { name: /Institutional GPA 3.50 2.00 Met/ })).toBeVisible();
    expect(screen.getByText(/CSCE 145, Fall 2025: Superseded attempt/)).toBeVisible();
    expect(screen.getByText("Ask your advisor about this")).toBeVisible();
    expect(screen.getAllByText(/The rule is printed as prose/)).toHaveLength(2);
    expect(screen.getByRole("heading", { name: "Credit no requirement uses" })).toBeVisible();
    expect(screen.getByRole("link", { name: /Bulletin: alpha/, hidden: true }))
      .toHaveAttribute("href", "https://academicbulletins.sc.edu/alpha/");
  });

  test("a confirmation and a picked option run the audit again", async () => {
    const { api, user } = openApp(routes);
    await openSaved(user);
    await user.click(step("Audit"));
    const confirm = await screen.findByRole("checkbox", { name: "Yes, I confirm this" });
    await user.click(screen.getByText("Pick the option you want"));
    await user.click(screen.getByRole("radio", { name: "Path 20" }));
    await waitFor(() => expect(bodies(api, "/api/v1/audit").at(-1)!.choices)
      .toEqual(["alpha/20"]));
    expect(await screen.findByText("2 other options, not picked")).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "Whichever fits my courses best" }));
    await waitFor(() => expect(bodies(api, "/api/v1/audit").at(-1)!.choices).toEqual([]));
    expect(confirm).toBeDefined();
    await user.click(await screen.findByRole("checkbox", { name: "Yes, I confirm this" }));
    await waitFor(() => expect(bodies(api, "/api/v1/audit").at(-1)!.attested)
      .toEqual(["alpha/placement"]));
    expect(await screen.findByText("2 other options, not needed")).toBeVisible();
    expect(screen.getByRole("checkbox", { name: "Yes, I confirm this" })).toBeChecked();
  });

  test("an error offers a way out", async () => {
    const { user } = openApp({ audit: failure(422, "invalid-audit", "Select a published alternative.") });
    await openSaved(user, { choices: ["alpha/gone"] });
    await user.click(step("Audit"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Select a published alternative.");
    await user.click(button("Clear my answers and picked options"));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /^Clear my answers/ })).toBeNull());
    expect(button("Change programs")).toBeEnabled();
  });

  test("a course code opens its details", async () => {
    const { user } = openApp(routes);
    await openSaved(user);
    await user.click(step("Audit"));
    await user.click(await screen.findByRole("button", { name: "CSCE 145" }));
    const dialog = screen.getByRole("dialog", { name: "CSCE 145" });
    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("graph", () => {
  const graph = {
    nodes: [
      graphNode("CSCE 145", { status: "complete" }),
      graphNode("CSCE 146", { depth: 1, notes: ["The map differs."], groups: [
        {
          id: "g1", kind: "prerequisite", text: "CSCE 145 (C or better)", status: "confirmed",
          drawn: true,
        },
        {
          id: "g2", kind: "prerequisite", text: "a placement score", status: "unresolved",
          drawn: false,
        },
      ] }),
    ],
    edges: [{
      source: "CSCE 145", target: "CSCE 146", group: "g1", min_grade: "C", concurrent: false,
      kind: "prerequisite",
    }],
    lists: [{
      program_id: "alpha", node_id: "free", label: "Free electives", required: true,
      rule: "Take 9 hours.", course_count: 300, courses: ["ACCT 222"],
    }],
  };

  test("small screens start with a table that holds the whole graph", async () => {
    const { user } = openApp({ graph });
    await openSaved(user);
    await user.click(step("Graph"));
    const row = await screen.findByRole("row", { name: /^CSCE 146/ });
    expect(row).toHaveTextContent("Eligible next");
    expect(row).toHaveTextContent("CSCE 145 (C or better) Met");
    expect(row).toHaveTextContent("a placement score Ask your advisor");
    expect(row).toHaveTextContent("The map differs.");
    expect(screen.getByRole("row", { name: /^CSCE 145/ })).toHaveTextContent("CSCE 146");
    expect(screen.getByText("First 1 of 300 courses")).toBeVisible();

    await user.click(within(row).getByRole("button", { name: "CSCE 146" }));
    expect(screen.getByRole("heading", { level: 2, name: "CSCE 146" })).toHaveFocus();
    expect(await screen.findByText("Title of CSCE 146", { selector: "dd" })).toBeVisible();
    await user.click(button("Close details"));
    expect(screen.getByRole("button", { name: "CSCE 146" })).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "CSCE 146" }));
    await user.selectOptions(screen.getByLabelText("Status"), "locked");
    expect(screen.getByText("Showing 0 of 2 courses")).toBeVisible();
    await user.click(button("Close details"));
    expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
    await user.click(button("Clear the filters"));
    expect(screen.getByText("Showing 2 of 2 courses")).toBeVisible();
  });

  test("an error can be retried", async () => {
    let calls = 0;
    const { user } = openApp({ graph: () => (++calls === 1 ? failure(503, "catalog-unavailable") : graph) });
    await openSaved(user);
    await user.click(step("Graph"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Stated by the API.");
    await user.click(button("Try again"));
    expect(await screen.findByText("Showing 2 of 2 courses")).toBeVisible();
  });
});
