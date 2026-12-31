# Accessibility

The goal is WCAG 2.2 level AA. This page says what was checked, how, and what was not.

## Checked on every pull request

The browser tests run in Chromium at the size of a phone and of a laptop.

- axe finds no violation of its WCAG 2.0, 2.1 and 2.2 A and AA rules on any step, in the light and the dark color scheme. Automated rules find only part of all problems.
- No step scrolls sideways.
- Courses are entered, and a plan is changed and locked, with the keyboard alone.
- Every course of the Computer Science graph is in sight and uncovered while it has the focus, at the first and at the largest zoom.
- After a step changes, the focus is on its heading.

## Checked by hand

On 2026-12-30, by Claude, one of the models that built the app. For each step it read the accessibility tree that Chromium exposes, walked the page with the Tab key and looked at the page at a width of 320 px.

| Checked | Result |
|---|---|
| Order | "Skip to main content" comes first, then the steps, then the page from top to bottom |
| Steps | The current one is marked for screen readers, and each step has one main heading |
| Focus | A solid 3 px outline on every control that was reached |
| Size of controls | At least 24 px. Most are 40 px or more |
| Tables | Each has a caption, and column and row headings |
| Messages | Loading, errors and results are announced |
| Color | Every status has an icon and a word as well as a color |
| 320 px | Everything can be read and used, and nothing is cut off |

One defect was found and fixed. Tabbing through the graph drawing on a phone could move the focus to a course that was off the screen or behind the zoom buttons. The drawing now moves to the course, beside the buttons, and zooms out when the course would not fit.

## Known limits

- **No screen reader was used.** Reading the accessibility tree shows what a screen reader is given, not how it sounds. Someone who uses NVDA, JAWS or VoiceOver should try the app.
- Nobody with a disability has tested it.
- Firefox and Safari were not checked.
- The graph drawing is hard to follow without seeing it. The table beside it holds the same courses, statuses and prerequisites.
- When one term holds two choices of the same kind, such as two laboratory sciences, their buttons have the same name. Either does the same.
