// Build-time reader of the published forecasts. Runs only during `next build`
// (and `next dev`): the static pages are made from the catalog and the
// metadata straight from the store, so they never depend on the API
// (decision of 2026-12-25).

import { readFile } from "node:fs/promises";
import path from "node:path";
import { WHOLE_SEASON } from "@/config/site";
import type { Catalog, CatalogEntry, ForecastMeta, Published, Scorecard } from "./types";

const SOURCE_VAR = "SEASONAL_PUBLISHED_SOURCE";
const EMPTY: Catalog = { schema: null, updated_utc: null, domains: {}, forecasts: [] };

function source(): string | null {
  const value = process.env[SOURCE_VAR]?.trim();
  return value ? value : null;
}

async function readJson<T>(relative: string): Promise<T> {
  const base = source();
  if (base === null) throw new Error(`${SOURCE_VAR} is not set`);
  if (/^https?:\/\//.test(base)) {
    const url = `${base.replace(/\/$/, "")}/${relative}`;
    const response = await fetch(url);
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return (await response.json()) as T;
  }
  return JSON.parse(await readFile(path.resolve(base, relative), "utf-8")) as T;
}

let cached: Promise<Catalog> | null = null;

/** The catalog; empty when no source is set, so the site still builds. */
export function getCatalog(): Promise<Catalog> {
  if (source() === null) return Promise.resolve(EMPTY);
  cached ??= readJson<Catalog>("catalog.json");
  return cached;
}

export async function getMeta(entry: CatalogEntry): Promise<ForecastMeta> {
  return getMetaAt(entry.path);
}

/** The metadata in a forecast's folder: an archived forecast the scorecard names. */
export async function getMetaAt(path: string): Promise<ForecastMeta> {
  return readJson<ForecastMeta>(`${path}/metadata.json`);
}

export type Choice = { country: string; season: string };

// With nothing published, one placeholder page per language is built, which
// says so: a static export needs at least one page per dynamic route.
export const NOTHING: Choice = { country: "none", season: "none" };

/** Every country and season with a published forecast, in catalog order. */
export async function getChoices(): Promise<Choice[]> {
  const seen = new Map<string, Choice>();
  for (const f of (await getCatalog()).forecasts) {
    seen.set(`${f.domain}/${f.season}`, { country: f.domain, season: f.season });
  }
  return [...seen.values()];
}

/**
 * The latest issue of a country and season, one entry per target: the whole
 * season first, then the sub-seasons in the order of the season's
 * configuration. Only the latest issue is shown, as each issue replaces the
 * one before (decision of 2026-12-30).
 */
export async function getLatest(country: string, season: string): Promise<Published[]> {
  const entries = (await getCatalog()).forecasts.filter(
    (f) => f.domain === country && f.season === season,
  );
  if (entries.length === 0) return [];
  const issue = entries.map((e) => e.issue).sort().at(-1);
  const latest = await Promise.all(
    entries
      .filter((e) => e.issue === issue)
      .map(async (entry) => ({ entry, meta: await getMeta(entry) })),
  );
  const order = (p: Published) => {
    if (p.entry.target === WHOLE_SEASON) return -1;
    const keys = Object.keys(p.meta.season_targets ?? {});
    const i = keys.indexOf(p.entry.target);
    return i < 0 ? keys.length : i;
  };
  return latest.sort((a, b) => order(a) - order(b));
}

/** One record of the public scorecard; null before anything is scored (phase 9). */
export async function getScorecard(
  country: string,
  season: string,
  record: "issued" | "demonstration",
): Promise<Scorecard | null> {
  if (source() === null) return null;
  try {
    return await readJson<Scorecard>(`${country}/${season}/scorecard_${record}.json`);
  } catch {
    return null;
  }
}

export async function getOutline(country: string): Promise<string | null> {
  return (await getCatalog()).domains[country]?.outline ?? null;
}
