// The published files the pipeline writes (src/seasonal/outputs/publish.py).
// They hold codes, never display text.

export type CatalogEntry = {
  domain: string;
  season: string;
  issue: string; // YYYY-MM
  target: string;
  season_year: number;
  start_month: number;
  status: string; // "demonstration" in phase 5
  model: string;
  path: string; // relative to the published root
};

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
  season_targets?: Record<string, number[]>;
  season_start_months?: number[];
  data_sources?: string[];
  season_year: number;
  start_month: number;
  issue: string;
  predictor_month: string;
  training_years: [number, number];
  tercile_reference_period: [number, number];
  created_utc: string;
  grid: { crs: string; resolution_deg: number; bounds: Bounds };
  status_geojson: string;
  status_codes: Record<string, number>;
  categories: string[];
  cells: Record<string, number>;
  category_shares: CategoryShares;
  layers: Record<string, Layer>;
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
  rpss: number | null;
};

export type PointResponse = {
  status: "forecast" | "no_reliable_forecast" | "outside_season" | "outside_country";
  most_likely?: string | null;
  cell: { lat: number; lon: number };
  values: PointValues | null;
};
