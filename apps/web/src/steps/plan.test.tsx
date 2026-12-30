import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { PlanCheckRequest, PlanRequest } from "../api/types";
import {
  failure, openApp, planned, plannedTerm, planResult, savedFile, type Routes,
} from "../testing";

type App = ReturnType<typeof openApp>;

const button = (name: string | RegExp) => screen.getByRole("button", { name });
const term = (name: string) => screen.getByRole("region", { name: new RegExp(`^${name}`) });
const spoken = () => document.querySelector("main > [role=status]")!.textContent;

const preferences = {
  start_term: "Fall 2027", max_hours: 16, include_summers: false, max_summer_hours: 6,
  max_terms: 12, locked_terms: [],
};
const aiu = { requirement: "alpha/core-aiu", options: ["ARTS 103", "THEA 200"] };

const built = planResult({
  outcome: "conditional",
  terms: [
    plannedTerm("Fall 2027", [
      planned("CSCE 146", { hours: 4, min_grade: "C", offering: "matches" }),
      planned("Core AIU", aiu),
    ]),
    plannedTerm("Spring 2028", [planned("CSCE 240", { prerequisites: "conditional" })]),
  ],
  open_items: ["Choose 3 hours for Core AIU."],
  warnings: ["The bulletin does not say when most courses are offered."],
});

/** Checks like the API: the plan as sent, with CSCE 240 refused in the first term. */
function check(init: RequestInit) {
  const { placements } = JSON.parse(init.body as string) as PlanCheckRequest;
  const names = [...new Set(placements.map((placement) => placement.term))].sort((a, b) =>
    a.slice(-4).localeCompare(b.slice(-4)));
  const terms = names.map((name) => plannedTerm(name, placements
    .filter((placement) => placement.term === name)
    .map((placement) => {
      if (placement.requirement) return planned("Core AIU", aiu);
      const early = placement.course === "CSCE 240" && name === "Fall 2027";
      return planned(placement.course!, early
        ? { prerequisites: "unmet", problems: ["Missing prerequisite: CSCE 146."] } : {});
    })));
  const broken = terms.some((entry) => entry.items.some((item) => item.problems.length));
  const unmet = placements.some((placement) => placement.course === "CSCE 146")
    ? [] : ["Alpha, B.S., CSCE 146: Take CSCE 146."];
  return planResult({ outcome: broken || unmet.length ? "needs_changes" : "complete", terms, unmet });
}

async function openPlan(routes: Routes = {}, saved: object = {}) {
  const app = openApp({ plan: built, check, ...routes });
  await app.user.upload(screen.getByLabelText("Open a saved file"), savedFile(saved));
  await screen.findByRole("heading", { level: 1, name: "Check your courses" });
  await app.user.click(button("Plan"));
  await screen.findByRole("heading", { level: 1, name: "Semester plan" });
  return app;
}

async function openBuilt(routes: Routes = {}) {
  const app = await openPlan(routes, { preferences });
  await app.user.click(button("Build my plan"));
  await screen.findByRole("heading", { name: /^Your plan/ });
  return app;
}

function sent<T>({ api }: App, path: string): T[] {
  return api.mock.calls.filter(([url]) => url === path)
    .map(([, init]) => JSON.parse(init!.body as string) as T);
}

const move = async ({ user }: App, name: RegExp, to: string) => {
  await user.click(button(name));
  await user.selectOptions(screen.getByLabelText("Move to"), to);
  await user.click(button("Move"));
};

test("asks for a program first", async () => {
  const { user } = openApp();
  await user.click(button("Plan"));
  await user.click(button("Choose your programs"));
  expect(await screen.findByRole("heading", { level: 1, name: "Choose your programs" })).toBeVisible();
});

test("builds with defaults, and shows each item's facts, open points and the disclaimer", async () => {
  const app = await openPlan();
  expect(screen.getByText(/Meeting times and seats are not checked/)).toBeVisible();
  await app.user.click(button("Build my plan"));
  expect(await screen.findByRole("heading", { name: /^Your plan 10 hours in 2 terms/ })).toHaveFocus();
  const [request] = sent<PlanRequest>(app, "/api/v1/plan");
  expect(request).toMatchObject({ locked: [], preferences: { max_hours: 16, include_summers: false } });
  expect(request!.audit.program_ids).toEqual(["alpha"]);
  expect(sent(app, "/api/v1/plan/check")).toEqual([]);

  expect(term("Fall 2027")).toHaveTextContent("7 hours");
  expect(screen.getByText("C or better needed · Prerequisites met · Offered in this season")).toBeVisible();
  expect(screen.getByText("Prerequisites met once you pass earlier courses · Offering unknown"))
    .toBeVisible();
  expect(within(term("Fall 2027")).getByText("Your choice")).toBeVisible();
  expect(screen.getByText("This plan works once you settle a few points")).toBeVisible();
  expect(screen.getByText("Choose 3 hours for Core AIU.")).toBeVisible();
  expect(screen.getByText(/last updated/)).toHaveTextContent("December 29, 2026");
  expect(spoken()).toMatch(/^Your plan is ready: 10 hours in 2 terms/);
});

test("limits go with the request", async () => {
  const app = await openPlan();
  await app.user.selectOptions(screen.getByLabelText("First term to plan"), "Fall 2027");
  await app.user.selectOptions(screen.getByLabelText("Most hours in a fall or spring"), "19");
  expect(screen.getByText(/Over 18 hours may need permission/)).toBeVisible();
  await app.user.click(screen.getByLabelText("Use summer terms"));
  await app.user.selectOptions(screen.getByLabelText("Most hours in a summer"), "9");
  await app.user.selectOptions(screen.getByLabelText("Most terms"), "5");
  await app.user.click(button("Build my plan"));
  await screen.findByRole("heading", { name: /^Your plan/ });
  expect(sent<PlanRequest>(app, "/api/v1/plan")[0]!.preferences).toEqual({
    start_term: "Fall 2027", max_hours: 19, include_summers: true, max_summer_hours: 9,
    max_terms: 5, locked_terms: [],
  });
});

test("a move is checked, its problem sits on the item and is announced, and it can be undone", async () => {
  const app = await openBuilt();
  await move(app, /^Change CSCE 240/, "Fall 2027");
  const moved = await screen.findByText("Missing prerequisite: CSCE 146.");
  expect(moved.closest(".plan-item")).toHaveTextContent("CSCE 240");
  expect(term("Fall 2027")).toContainElement(moved);
  expect(button("Change CSCE 240, Fall 2027")).toHaveFocus();
  expect(spoken()).toBe("Moved CSCE 240 to Fall 2027. Missing prerequisite: CSCE 146. " +
    "This plan needs changes. 1 place does not fit.");
  await app.user.click(button("CSCE 240, Fall 2027"));
  expect(button("Change CSCE 240, Fall 2027")).toHaveFocus();

  await app.user.click(button("Undo last change"));
  await waitFor(() => expect(screen.queryByText("Missing prerequisite: CSCE 146.")).toBeNull());
  expect(term("Spring 2028")).toHaveTextContent("CSCE 240");
  expect(screen.getByRole("heading", { name: /^Your plan/ })).toHaveFocus();
});

test("an item can be dragged to another term", async () => {
  const app = await openBuilt();
  const data = new Map<string, string>();
  const dataTransfer = {
    setData: (type: string, value: string) => data.set(type, value),
    getData: (type: string) => data.get(type) ?? "",
    get types() { return [...data.keys()]; },
  };
  fireEvent.dragStart(button(/^Change CSCE 240/).closest("li")!, { dataTransfer });
  fireEvent.dragOver(term("Fall 2027"), { dataTransfer });
  fireEvent.drop(term("Fall 2027"), { dataTransfer });
  expect(await screen.findByText("Missing prerequisite: CSCE 146.")).toBeVisible();
  expect(sent<PlanCheckRequest>(app, "/api/v1/plan/check")).toHaveLength(1);
});

test("a choice is filled with a suggestion, and a wrong code is explained", async () => {
  const app = await openBuilt();
  await app.user.click(button(/^Change Core AIU/));
  const field = screen.getByLabelText("Course you choose");
  await app.user.type(field, "art");
  await app.user.click(button("Use this course"));
  expect(field).toBeInvalid();
  expect(field).toHaveFocus();
  expect(field).toHaveAccessibleDescription(/such as CSCE 145/);
  await app.user.clear(field);
  await app.user.click(button("ARTS 103"));
  await app.user.click(button("Use this course"));
  expect(await screen.findByText("This plan covers everything")).toBeVisible();
  expect(button("Change ARTS 103, Fall 2027")).toHaveFocus();
  expect(button("Change ARTS 103, Fall 2027")).toHaveAttribute("aria-expanded", "false");
  expect(screen.queryByRole("button", { name: "Use this course" })).toBeNull();
  expect(sent<PlanCheckRequest>(app, "/api/v1/plan/check").at(-1)!.placements)
    .toContainEqual({ course: "ARTS 103", term: "Fall 2027" });
});

test("courses can be added and removed, and a gap is listed", async () => {
  const app = await openBuilt();
  await app.user.click(button(/^Change CSCE 146/));
  await app.user.click(button("Remove from plan"));
  expect(await screen.findByText("Alpha, B.S., CSCE 146: Take CSCE 146.")).toBeVisible();
  expect(spoken()).toMatch(/^Removed CSCE 146 from Fall 2027\./);
  const form = screen.getByRole("form", { name: "Add a course" });
  await app.user.type(within(form).getByLabelText("Course code"), "csce146");
  await app.user.selectOptions(within(form).getByLabelText("Term"), "Spring 2029");
  await app.user.click(button("Add to plan"));
  expect(await screen.findByText("This plan covers everything")).toBeVisible();
  expect(term("Spring 2029")).toHaveTextContent("CSCE 146");
  expect(term("Fall 2028")).toHaveTextContent("Nothing planned");
});

test("locks are sent when rebuilding, and need no check", async () => {
  const app = await openBuilt();
  await app.user.click(button("Lock CSCE 240, Spring 2028"));
  await app.user.click(button(/^Lock Core AIU/));
  expect(button("Lock CSCE 240, Spring 2028")).toHaveAttribute("aria-pressed", "true");
  expect(sent(app, "/api/v1/plan/check")).toEqual([]);
  await app.user.click(button("Rebuild around my 2 locks"));
  await waitFor(() => expect(sent<PlanRequest>(app, "/api/v1/plan")[1]?.locked).toEqual([
    { requirement: "alpha/core-aiu", hours: 3, term: "Fall 2027" },
    { course: "CSCE 240", term: "Spring 2028" },
  ]));
});

test("a locked term keeps what it holds and takes nothing new", async () => {
  const held = planResult({ ...built, terms: built.terms.map((entry) => ({
    ...entry, items: entry.items.map((item) => ({ ...item, locked: entry.term === "Fall 2027" })),
  })) });
  let calls = 0;
  const app = await openBuilt({ plan: () => (++calls === 1 ? built : held) });
  await app.user.click(button(/^Lock Core AIU/));
  await app.user.click(button("Lock term Fall 2027"));
  expect(button("Lock term Fall 2027")).toHaveAttribute("aria-pressed", "true");
  expect(spoken()).toBe("Locked Fall 2027. Rebuilding leaves it as it is.");
  expect(screen.queryByRole("button", { name: "Lock CSCE 146, Fall 2027" })).toBeNull();
  expect(sent(app, "/api/v1/plan/check")).toEqual([]);

  await app.user.click(button("Rebuild around my lock"));
  await waitFor(() => expect(sent<PlanRequest>(app, "/api/v1/plan")).toHaveLength(2));
  const request = sent<PlanRequest>(app, "/api/v1/plan")[1]!;
  expect(request.preferences.locked_terms).toEqual(["Fall 2027"]);
  expect(request.locked).toEqual([
    { course: "CSCE 146", term: "Fall 2027" },
    { requirement: "alpha/core-aiu", hours: 3, term: "Fall 2027" },
  ]);

  // Unlocking the term frees what only the term held.
  await waitFor(() => expect(button("Lock term Fall 2027")).toBeEnabled());
  await app.user.click(button("Lock term Fall 2027"));
  expect(button("Lock CSCE 146, Fall 2027")).toHaveAttribute("aria-pressed", "false");
  expect(button("Lock Core AIU, Fall 2027")).toHaveAttribute("aria-pressed", "true");
});

test("when no plan fits, the reasons and ways out are shown and the old plan stays", async () => {
  let calls = 0;
  const { user } = await openBuilt({ plan: () => (++calls === 1 ? built : planResult({
    outcome: "infeasible",
    blockers: ["Finish in 12 terms, from Fall 2027 to Spring 2033", "CSCE 240 is locked in Spring 2028"],
  })) });
  await user.click(button("Build a new plan"));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("No plan fits these settings");
  expect(alert).toHaveTextContent("CSCE 240 is locked in Spring 2028");
  expect(alert).toHaveTextContent("Unlock or move one of the locked items.");
  expect(alert).toHaveTextContent("Your plan below is unchanged.");
  expect(term("Spring 2028")).toHaveTextContent("CSCE 240");
});

test("a lock outside the terms is named before anything is sent", async () => {
  const app = await openBuilt();
  await app.user.click(button("Lock CSCE 240, Spring 2028"));
  await app.user.selectOptions(screen.getByLabelText("Most terms"), "1");
  await app.user.click(button("Rebuild around my lock"));
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent("Your limits allow Fall 2027 to Fall 2027, without summers.");
  expect(within(alert).getByText("CSCE 240, Spring 2028")).toBeVisible();
  expect(sent(app, "/api/v1/plan")).toHaveLength(1);
});

test("a locked term outside the terms is named too", async () => {
  const app = await openBuilt();
  await app.user.click(button("Lock term Spring 2028"));
  await app.user.selectOptions(screen.getByLabelText("Most terms"), "1");
  await app.user.click(button("Rebuild around my lock"));
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("CSCE 240, Spring 2028")).toBeVisible();
  expect(sent(app, "/api/v1/plan")).toHaveLength(1);
});

test("an item's own lock does not spread to the same choice in a locked term", async () => {
  const twice = (locked: boolean) => planResult({ ...built, terms: ["Fall 2027", "Spring 2028"].map(
    (name) => plannedTerm(name, [planned("Core AIU", { ...aiu, locked })]),
  ) });
  let calls = 0;
  const app = await openBuilt({ plan: () => twice(++calls > 1) });
  await app.user.click(button("Lock Core AIU, Fall 2027"));
  await app.user.click(button("Lock term Spring 2028"));
  await app.user.click(button("Rebuild around my 2 locks"));
  await waitFor(() => expect(sent<PlanRequest>(app, "/api/v1/plan")).toHaveLength(2));
  await waitFor(() => expect(button("Lock term Spring 2028")).toBeEnabled());
  await app.user.click(button("Lock term Spring 2028"));
  expect(button("Lock Core AIU, Fall 2027")).toHaveAttribute("aria-pressed", "true");
  expect(button("Lock Core AIU, Spring 2028")).toHaveAttribute("aria-pressed", "false");
});

test.each([
  ["the work limit", planResult({ outcome: "search_limit" }), "We ran out of time"],
  ["a refusal", failure(422, "invalid-plan", "A locked course is outside the terms."), "outside the terms"],
  ["no catalog", failure(503, "catalog-unavailable"), "Try again in a minute"],
])("%s is explained, without a plan", async (_name, plan, text) => {
  const { user } = await openPlan({ plan });
  await user.click(button("Build my plan"));
  expect(await screen.findByRole("alert")).toHaveTextContent(text);
  expect(screen.queryByRole("heading", { name: /^Your plan/ })).toBeNull();
  expect(button("Build my plan")).toBeEnabled();
});

test("building can be cancelled, and a late answer is dropped", async () => {
  let answer: (plan: object) => void = () => {};
  const { api, user } = await openPlan({
    plan: () => new Promise<object>((resolve) => { answer = resolve; }),
  });
  await user.click(button("Build my plan"));
  expect(screen.getByRole("progressbar", { name: "Building your plan" })).toBeVisible();
  await user.click(button("Build my plan"));
  expect(api.mock.calls.filter(([url]) => url === "/api/v1/plan")).toHaveLength(1);
  await user.click(button("Cancel"));
  expect(button("Build my plan")).toHaveFocus();
  expect(spoken()).toBe("Stopped building.");
  answer(built);
  await new Promise((resolve) => setTimeout(resolve, 20));
  expect(screen.queryByRole("heading", { name: /^Your plan/ })).toBeNull();
});

test("a saved plan is checked when it is opened, and again after an error", async () => {
  let calls = 0;
  const app = await openPlan(
    { check: (init) => (++calls === 1 ? failure(503, "catalog-unavailable") : check(init)) },
    { preferences, plan: [{
      id: "p1", course: "CSCE 146", requirement: null, label: "CSCE 146", hours: 4,
      term: "Fall 2027", locked: true,
    }] },
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("We could not check this plan");
  expect(button("Lock CSCE 146, Fall 2027")).toHaveAttribute("aria-pressed", "true");
  await app.user.click(button("Try again"));
  expect(await screen.findByText("This plan covers everything")).toBeVisible();
  expect(sent(app, "/api/v1/plan")).toEqual([]);
});

test("a finished degree has nothing to plan", async () => {
  const { user } = await openPlan({ plan: planResult() });
  await user.click(button("Build my plan"));
  expect(await screen.findByText("Nothing left to plan")).toBeVisible();
});
