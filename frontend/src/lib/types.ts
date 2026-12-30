// The published files the pipeline writes (src/seasonal/outputs/publish.py).
// They hold codes, never display text.

export type CatalogEntry = {
  domain: string;
  season: string;
  issue: string; // YYYY-MM
  target: string;
  season_year: number;
  start_month: number;
  status: string; // "demonstration" until phase 8
  kind?: Kind;
  model: string;
  path: string; // relative to the published root
};

// A forecast, or a target already complete at the issue, shown as observed
// (decision of 2026-12-30).
export type Kind = "forecast" | "observed";

export type Catalog = {
  schema: number | null;
  updated_utc: string | null;
  domains: Record<string, { outline: string | null }>;
  forecasts: CatalogEntry[];
};

export type Layer = {
  variable: string;
  units: string; // "percent", "probability" or "score"
  cog: string;
  pmtiles: string;
  breaks: number[];
  colours: string[];
  masked_by_skill: boolean;
  no_reliable_forecast_colour: string;
  min_zoom: number;
  max_zoom: number;
  tiles: number;
};

export type Bounds = { west: number; south: number; east: number; north: number };

export type CategoryShares = {
  below: number;
  near: number;
  above: number;
  no_reliable_forecast: number;
  outside_season: number;
};

export type ForecastMeta = {
  schema: number;
  status: string;
  model: string;
  domain: string;
  season: string;
  target: string;
  target_months: number[];
  kind?: Kind;
  observed_months?: number[]; // months of the target already observed at the issue
  forecast_months?: number[];
  preliminary_months?: number[]; // observed months read from preliminary CHIRPS
  season_targets?: Record<string, number[]>;
  season_start_months?: number[];
  data_sources?: string[];
  season_year: number;
  start_month: number;
  issue: string;
  predictor_month?: string; // a forecast only
  training_years?: [number, number]; // a forecast only
  tercile_reference_period: [number, number];
  created_utc: string;
  grid: { crs: string; resolution_deg: number; bounds: Bounds };
  status_geojson: string;
  status_codes: Record<string, number>;
  categories: string[];
  cells: Record<string, number>;
  category_shares: CategoryShares;
  layers: Record<string, Layer>;
  skill_mask?: { score: string; period: string; years: [number, number] }; // a forecast only
};

// One forecast with where it lives: what a page is built from.
export type Published = { entry: CatalogEntry; meta: ForecastMeta };

export type PointValues = {
  percent_of_normal: number | null;
  prob_below: number | null;
  prob_near: number | null;
  prob_above: number | null;
  median_mm: number | null;
  normal_mm: number | null;
  tercile_lower_mm: number | null;
  tercile_upper_mm: number | null;
  rpss?: number | null;
  observed_part_mm?: number | null; // a forecast with months already observed
  observed_mm?: number | null; // an observed target
};

export type PointResponse = {
  status: "forecast" | "no_reliable_forecast" | "outside_season" | "outside_country" | "observed";
  most_likely?: string | null;
  observed_category?: string | null;
  cell: { lat: number; lon: number };
  values: PointValues | null;
};
