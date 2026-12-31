import base from "./playwright.config";

/** Takes the README screenshots: `npm run build && npm run screenshots`. Not a test, so CI skips it. */
const config = {
  ...base,
  testMatch: "screenshots.ts",
  workers: 1,
  projects: [
    { name: "laptop", use: { viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1.5 } },
    { name: "phone", use: { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 } },
  ],
};

export default config;
