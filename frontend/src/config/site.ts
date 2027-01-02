// Site-wide settings. The site name is kept in this one value (CLAUDE.md, Frontend stack).
export const SITE_NAME = "East Africa Seasonal Outlook";

// The specification the method links point to.
export const METHODOLOGY_URL =
  "https://github.com/YonSci/seasonal-forecast-system/blob/main/docs/methodology.md";

// The map layers, in the order of the layer switch. Keys are those of config/maps.yaml.
export const LAYER_ORDER = [
  "outlook",
  "prob_below",
  "prob_near",
  "prob_above",
  "skill",
  "threshold_dry_1_in_5",
  "threshold_dry_1_in_10",
  "threshold_wet_1_in_5",
] as const;

// The whole season is shown first; sub-season targets follow in their order.
export const WHOLE_SEASON = "season";
