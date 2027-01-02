import { defineConfig, devices } from "@playwright/test";

// The phase evidence: screenshots of the built site, reading the real published
// outputs. Needs the three local servers running (see README.md): the static
// site on 3000, the published store on 8081 and the API on 8000. Not run in CI,
// which has no published forecast.
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  fullyParallel: false,
  // One browser at a time: with two, map pages sometimes failed to load from
  // the local static server (phase 9 report; decision of 2027-01-02).
  workers: 1,
  reporter: "list",
  use: {
    baseURL: process.env.SITE_URL ?? "http://localhost:3000",
    trace: "off",
    // PW_CHANNEL=msedge uses the installed Edge instead of Playwright's Chromium.
    channel: process.env.PW_CHANNEL || undefined,
  },
  projects: [
    {
      name: "desktop",
      use: {
        ...devices["Desktop Chrome"],
        viewport: { width: 1280, height: 900 },
        channel: process.env.PW_CHANNEL || undefined,
      },
    },
    { name: "phone", use: { ...devices["Pixel 7"], channel: process.env.PW_CHANNEL || undefined } },
  ],
});
