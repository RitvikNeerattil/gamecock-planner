import { defineConfig } from "@playwright/test";

/**
 * By default this starts the API over the committed catalog files and the production web build,
 * so run `npm run build` first. Set E2E_BASE_URL to test a running stack, as CI does with Compose.
 */
const stack = process.env.E2E_BASE_URL;
const python = process.env.PYTHON ?? "python";
const API_PORT = 8124;
const WEB_PORT = 3124;

export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/render-pdfs.ts",
  // The API reads two PDFs at a time and turns away a third.
  workers: 2,
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  timeout: 45_000,
  expect: { timeout: 10_000 },
  reporter: "list",
  use: {
    baseURL: stack ?? `http://127.0.0.1:${WEB_PORT}`,
    browserName: "chromium",
    contextOptions: { reducedMotion: "reduce" },
    actionTimeout: 10_000,
    trace: "retain-on-failure",
  },
  projects: [
    { name: "phone", use: { viewport: { width: 320, height: 640 }, hasTouch: true } },
    { name: "laptop", use: { viewport: { width: 1280, height: 800 } } },
  ],
  webServer: stack ? undefined : [
    {
      command: `"${python}" -m uvicorn tools.dev_api:app --port ${API_PORT}`,
      cwd: "../..",
      url: `http://127.0.0.1:${API_PORT}/api/v1/meta`,
    },
    {
      command: "node e2e/serve.mjs",
      env: { PORT: String(WEB_PORT), API_INTERNAL_ORIGIN: `http://127.0.0.1:${API_PORT}` },
      url: `http://127.0.0.1:${WEB_PORT}`,
    },
  ],
});
