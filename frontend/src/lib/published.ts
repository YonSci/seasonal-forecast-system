// Build-time reader of the published forecasts. Runs only during `next build`
// (and `next dev`): the static pages are made from the catalog and the
// metadata straight from the store, so they never depend on the API
// (decision of 2026-12-25).

import { readFile } from "node:fs/promises";
import path from "node:path";
import { WHOLE_SEASON } from "@/config/site";
import type { Catalog, CatalogEntry, ForecastMeta, Published } from "./types";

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
  return readJson<ForecastMeta>(`${entry.path}/metadata.json`);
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

/** The latest issue of a country and season, one entry per target, whole season first. */
export async function getLatest(country: string, season: string): Promise<Published[]> {
  const entries = (await getCatalog()).forecasts.filter(
    (f) => f.domain === country && f.season === season,
  );
  if (entries.length === 0) return [];
  const issue = entries.map((e) => e.issue).sort().at(-1);
  const latest = entries
    .filter((e) => e.issue === issue)
    .sort((a, b) => Number(b.target === WHOLE_SEASON) - Number(a.target === WHOLE_SEASON));
  return Promise.all(latest.map(async (entry) => ({ entry, meta: await getMeta(entry) })));
}

export async function getOutline(country: string): Promise<string | null> {
  return (await getCatalog()).domains[country]?.outline ?? null;
}
