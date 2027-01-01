import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import path from "node:path";

// FIGURES_DIR names the phase report's folder; phase 6's by default.
const FIGURES = path.resolve(__dirname, "../..", process.env.FIGURES_DIR ?? "docs/progress/figures/phase-6");
const HOME = "/en/ethiopia/belg/";
const MAP = "/en/ethiopia/belg/map/";
const API = (process.env.API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const ADDIS = { lat: 9.03, lon: 38.74 };
const WORDS: Record<string, string> = {
  below: "Drier than usual",
  near: "Near normal",
  above: "Wetter than usual",
};

type Entry = { domain: string; season: string; issue: string; target: string; kind: string };

/** The latest issue's catalogue entries: the issue the site shows. */
async function latest(request: APIRequestContext): Promise<Entry[]> {
  const all = ((await (await request.get(`${API}/v1/catalog`)).json()).forecasts as Entry[]).filter(
    (e) => e.domain === "ethiopia" && e.season === "belg",
  );
  const issue = all.map((e) => e.issue).sort().at(-1);
  return all.filter((e) => e.issue === issue);
}

/** What the API says at Addis Ababa for one target: the panel must show the same. */
async function addisFromApi(request: APIRequestContext, e: Entry) {
  const url = `${API}/v1/forecasts/${e.domain}/${e.season}/${e.issue}/${e.target}/point`;
  const body = await (await request.get(url, { params: ADDIS })).json();
  return body as { status: string; most_likely?: string | null; observed_category?: string };
}

function watchErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  page.on("pageerror", (e) => errors.push(e.message));
  return errors;
}

async function setTheme(page: Page, theme: "light" | "dark") {
  await page.addInitScript((t) => localStorage.setItem("theme", t), theme);
}

/**
 * A map page screenshot at the window size. A full-page screenshot resizes the
 * window, which resizes the map (its height follows the window height) and can
 * catch it before it has redrawn; the side panel, which may lie below the
 * window, is taken on its own.
 */
async function mapShot(page: Page, name: string, panel = false) {
  await page.screenshot({ path: `${FIGURES}/${name}.png` });
  if (panel) await page.locator("aside").screenshot({ path: `${FIGURES}/${name}_panel.png` });
}

async function mapIdle(page: Page) {
  const map = page.getByTestId("forecast-map");
  await expect(map).toHaveAttribute("data-map-state", "idle", { timeout: 30_000 });
}

for (const theme of ["light", "dark"] as const) {
  test(`home page, ${theme}`, async ({ page }, info) => {
    const errors = watchErrors(page);
    await setTheme(page, theme);
    await page.goto(HOME);
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Belg season in Ethiopia");
    await expect(page.getByRole("note")).toContainText("Demonstration only");
    // one outlook card per target of the latest issue; a complete target shows the rainfall that fell
    await expect(page.getByText("Wetter than usual", { exact: true }).first()).toBeVisible();
    await expect(page.getByText(/: rainfall that fell$/)).toBeVisible();
    await page.screenshot({
      path: `${FIGURES}/site_home_${info.project.name}_${theme}.png`,
      fullPage: true,
    });
    expect(errors).toEqual([]);
  });
}

test("map page: layers, legend and a tapped place", async ({ page, request }, info) => {
  const errors = watchErrors(page);
  const season = (await latest(request)).find((e) => e.target === "season")!;
  const addis = await addisFromApi(request, season);
  await setTheme(page, "light");
  await page.goto(MAP);
  await mapIdle(page);
  await expect(page.getByRole("radio", { name: "Rainfall outlook" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("Expected rainfall, % of normal")).toBeVisible();
  await expect(page.getByText("No reliable forecast").first()).toBeVisible();
  const shot = (name: string, panel = false) => mapShot(page, `site_map_${info.project.name}_${name}`, panel);
  await shot("outlook");

  // the chance of a wetter season, then reliability; the layer is kept in the address
  await page.getByRole("radio", { name: "Chance of a wetter season" }).click();
  await expect(page).toHaveURL(/layer=prob_above/);
  await mapIdle(page);
  await shot("prob_above");
  await page.getByRole("radio", { name: "Reliability" }).click();
  await mapIdle(page);
  await shot("skill");

  // tap Addis Ababa: the values come from the API
  await page.getByRole("radio", { name: "Rainfall outlook" }).click();
  await mapIdle(page);
  await page.getByTestId("forecast-map").click({ position: await pixelOf(page, ADDIS) });
  const panel = page.getByRole("region", { name: /^At / });
  if (addis.status === "forecast") {
    await expect(panel).toContainText(`Most likely: ${WORDS[addis.most_likely!]}`, { timeout: 30_000 });
  } else {
    await expect(panel).toContainText("No reliable forecast", { timeout: 30_000 });
  }
  await expect(panel).toContainText("Skill score (RPSS)");
  await mapIdle(page);
  await shot("point", true);
  expect(errors).toEqual([]);
});

test("map page: a part of the season already measured", async ({ page, request }, info) => {
  const errors = watchErrors(page);
  const observed = (await latest(request)).find((e) => e.kind === "observed");
  test.skip(!observed, "the latest issue has no part of the season already measured");
  const addis = await addisFromApi(request, observed!);
  await setTheme(page, "light");
  await page.goto(MAP);
  await mapIdle(page);
  await page.getByRole("combobox", { name: "Part of season" }).selectOption(observed!.target);
  await expect(page).toHaveURL(new RegExp(`target=${observed!.target}`));
  await mapIdle(page);
  // one layer only, the rainfall that fell, with its own legend and no grey class
  await expect(page.getByRole("radio")).toHaveCount(1);
  await expect(page.getByRole("radio", { name: "Rainfall that fell" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("Rainfall that fell, % of normal")).toBeVisible();
  await expect(page.getByText("No reliable forecast")).toHaveCount(0);
  await page.getByTestId("forecast-map").click({ position: await pixelOf(page, ADDIS) });
  const panel = page.getByRole("region", { name: /^At / });
  await expect(panel).toContainText(`Measured: ${WORDS[addis.observed_category!]}`, { timeout: 30_000 });
  await expect(panel).toContainText("Rainfall that fell");
  await mapIdle(page);
  await mapShot(page, `site_map_${info.project.name}_observed_${observed!.target}`, true);
  expect(errors).toEqual([]);
});

test("map page: a place chosen by its coordinates, with the keyboard", async ({ page, request }, info) => {
  const errors = watchErrors(page);
  const season = (await latest(request)).find((e) => e.target === "season")!;
  const addis = await addisFromApi(request, season);
  await setTheme(page, "light");
  await page.goto(MAP);
  await mapIdle(page);
  const form = page.getByRole("form", { name: "Choose a place by its coordinates" });
  // a place off the map is refused, with the range to type
  await form.getByLabel("Latitude (°N)").fill("40");
  await form.getByLabel("Longitude (°E)").fill(String(ADDIS.lon));
  await form.getByLabel("Longitude (°E)").press("Enter");
  await expect(form.getByRole("alert")).toContainText("Type a latitude from");
  await expect(page.getByRole("region", { name: /^At / })).toHaveCount(0);
  // Addis Ababa, typed and sent with Enter: the same values as a tap
  await form.getByLabel("Latitude (°N)").fill(String(ADDIS.lat));
  await form.getByLabel("Longitude (°E)").press("Enter");
  const panel = page.getByRole("region", { name: /^At / });
  if (addis.status === "forecast") {
    await expect(panel).toContainText(`Most likely: ${WORDS[addis.most_likely!]}`, { timeout: 30_000 });
  } else {
    await expect(panel).toContainText("No reliable forecast", { timeout: 30_000 });
  }
  await expect(form.getByRole("alert")).toHaveCount(0);
  await mapIdle(page);
  await mapShot(page, `site_map_${info.project.name}_coordinates`, true);
  expect(errors).toEqual([]);
});

/** The pixel of a place on the map, from the bounds it shows (Web Mercator). */
async function pixelOf(page: Page, p: { lat: number; lon: number }) {
  const map = page.getByTestId("forecast-map");
  const [w, s, e, n] = JSON.parse((await map.getAttribute("data-map-bounds"))!) as number[];
  const box = (await map.boundingBox())!;
  const y = (lat: number) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
  return {
    x: ((p.lon - w) / (e - w)) * box.width,
    y: ((y(n) - y(p.lat)) / (y(n) - y(s))) * box.height,
  };
}

test("a forecast with preliminary rainfall says so", async ({ page, request }, info) => {
  const errors = watchErrors(page);
  const metas = await Promise.all(
    (await latest(request)).map(async (e) => ({
      entry: e,
      meta: await (await request.get(`${API}/v1/forecasts/${e.domain}/${e.season}/${e.issue}/${e.target}`)).json(),
    })),
  );
  const prelim = metas.filter((m) => (m.meta.preliminary_months ?? []).length > 0);
  test.skip(prelim.length === 0, "the latest issue uses no preliminary rainfall");
  await setTheme(page, "light");
  await page.goto(HOME);
  // one line per card whose forecast used preliminary rainfall
  await expect(page.getByText(/is a first estimate and may change\.$/)).toHaveCount(prelim.length);
  await page.screenshot({ path: `${FIGURES}/site_home_${info.project.name}_preliminary.png`, fullPage: true });
  const season = prelim.find((m) => m.entry.target === "season") ?? prelim[0];
  await page.goto(`${MAP}?target=${season.entry.target}`);
  await mapIdle(page);
  await page.getByTestId("forecast-map").click({ position: await pixelOf(page, ADDIS) });
  const panel = page.getByRole("region", { name: /^At / });
  await expect(panel).toContainText("is a first estimate and may change.", { timeout: 30_000 });
  await mapIdle(page);
  await mapShot(page, `site_map_${info.project.name}_preliminary`, true);
  expect(errors).toEqual([]);
});
