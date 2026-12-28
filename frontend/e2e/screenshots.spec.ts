import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const FIGURES = path.resolve(__dirname, "../../docs/progress/figures/phase-5");
const HOME = "/en/ethiopia/belg/";
const MAP = "/en/ethiopia/belg/map/";
const ADDIS = { lat: 9.03, lon: 38.74 };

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
    await expect(page.getByText("Wetter than usual", { exact: true })).toBeVisible();
    await page.screenshot({
      path: `${FIGURES}/site_home_${info.project.name}_${theme}.png`,
      fullPage: true,
    });
    expect(errors).toEqual([]);
  });
}

test("map page: layers, legend and a tapped place", async ({ page }, info) => {
  const errors = watchErrors(page);
  await setTheme(page, "light");
  await page.goto(MAP);
  await mapIdle(page);
  await expect(page.getByRole("radio", { name: "Rainfall outlook" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText("Expected rainfall, % of normal")).toBeVisible();
  await expect(page.getByText("No reliable forecast").first()).toBeVisible();
  const shot = (name: string) =>
    page.screenshot({ path: `${FIGURES}/site_map_${info.project.name}_${name}.png`, fullPage: true });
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
  await expect(panel).toContainText("Most likely: Wetter than usual", { timeout: 30_000 });
  await expect(panel).toContainText("Skill score (RPSS)");
  await mapIdle(page);
  await shot("point");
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
