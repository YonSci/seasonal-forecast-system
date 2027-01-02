"use client";

// The scorecard's maps (methodology, Public scorecard): a forecast as it was
// archived, beside the rainfall category that happened. One pair at a time: a
// page can hold only a few live maps. Each choice mounts its maps afresh: the category maps
// share one folder, the store's root, which alone would not rebuild a map.

import dynamic from "next/dynamic";
import { useTranslations } from "next-intl";
import { useId, useState } from "react";
import type { Layer } from "@/lib/types";
import type { MapMeta } from "./ForecastMap";
import { Legend } from "./Legend";

const PUBLISHED_URL = process.env.NEXT_PUBLIC_PUBLISHED_URL?.replace(/\/$/, "") ?? "";

function Loading() {
  const t = useTranslations("map");
  return (
    <div className="flex h-full items-center justify-center text-muted" aria-live="polite">
      {t("loading")}
    </div>
  );
}

const ForecastMap = dynamic(() => import("./ForecastMap"), { ssr: false, loading: Loading });

export type Comparison = {
  key: string; // issue/target
  name: string; // the menu's text: issue and part of the season
  forecastLabel: string; // the two maps' accessible names
  observedLabel: string;
  folder: string; // the archived forecast's folder
  meta: MapMeta;
  outlook: Layer;
  observed: { pmtiles: string; colours: string[]; minZoom: number; maxZoom: number };
};

function noPick() {}

export function ComparisonMaps({ items, outline }: { items: Comparison[]; outline: string | null }) {
  const t = useTranslations("scorecard");
  const map = useTranslations("map");
  const point = useTranslations("point");
  const id = useId();
  const [key, setKey] = useState(items[0]?.key);
  const item = items.find((i) => i.key === key) ?? items[0];
  if (!item) return null;
  if (PUBLISHED_URL === "") return <p className="text-muted">{map("notConfigured")}</p>;
  const outlineUrl = outline ? `${PUBLISHED_URL}/${outline}` : null;
  // The category map lives beside the season's issues, not in a forecast's folder;
  // its grey cells are the forecast's, and it has no skill of its own to mask.
  const observedLayer: Layer = {
    ...item.outlook,
    variable: "observed_category",
    units: "category",
    pmtiles: item.observed.pmtiles,
    cog: "",
    colours: item.observed.colours,
    breaks: [],
    masked_by_skill: false,
    status_geojson: `${item.folder}/${item.meta.status_geojson}`,
    min_zoom: item.observed.minZoom,
    max_zoom: item.observed.maxZoom,
  };
  const words = [point("drier"), point("normal"), point("wetter")];
  return (
    <div>
      <h3 className="font-semibold">{t("mapsHeading")}</h3>
      <label htmlFor={`${id}-pick`} className="mt-2 block text-sm text-muted">
        {t("mapsChoose")}
      </label>
      <select
        id={`${id}-pick`}
        value={item.key}
        onChange={(e) => setKey(e.target.value)}
        className="mt-1 rounded-md border border-border bg-surface px-2 py-1 text-sm"
      >
        {items.map((i) => (
          <option key={i.key} value={i.key}>
            {i.name}
          </option>
        ))}
      </select>
      <div className="mt-3 grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2">
          <p className="text-sm font-semibold">{t("forecastMap")}</p>
          <div className="h-[320px] overflow-hidden rounded-card border border-border">
            <ForecastMap
              key={`forecast/${item.key}`}
              meta={item.meta}
              layers={{ outlook: item.outlook }}
              order={["outlook"]}
              folderUrl={`${PUBLISHED_URL}/${item.folder}`}
              outlineUrl={outlineUrl}
              layer="outlook"
              attribution={map("attribution")}
              label={item.forecastLabel}
              picked={null}
              onPick={noPick}
            />
          </div>
          <Legend layerKey="outlook" layer={item.outlook} />
        </div>
        <div className="flex flex-col gap-2">
          <p className="text-sm font-semibold">{t("observedMap")}</p>
          <div className="h-[320px] overflow-hidden rounded-card border border-border">
            <ForecastMap
              key={`observed/${item.key}`}
              meta={item.meta}
              layers={{ observed: observedLayer }}
              order={["observed"]}
              folderUrl={PUBLISHED_URL}
              outlineUrl={outlineUrl}
              layer="observed"
              attribution={map("attribution")}
              label={item.observedLabel}
              picked={null}
              onPick={noPick}
            />
          </div>
          <figure className="rounded-card border border-border bg-surface p-4">
            <figcaption className="text-sm font-semibold">{t("observedLegend")}</figcaption>
            <ul className="mt-3 space-y-1.5 text-sm">
              {item.observed.colours.map((c, i) => (
                <li key={c} className="flex items-center gap-2">
                  <span aria-hidden className="inline-block h-3.5 w-5 shrink-0 rounded-sm" style={{ background: c }} />
                  <span>{words[i]}</span>
                </li>
              ))}
              <li className="flex items-center gap-2 border-t border-border pt-3">
                <span aria-hidden className="inline-block h-3.5 w-5 shrink-0 rounded-sm border-[1.5px] border-[var(--color-map-dry-outline)]" />
                <span>{map("outsideSeason")}</span>
              </li>
            </ul>
          </figure>
        </div>
      </div>
    </div>
  );
}
