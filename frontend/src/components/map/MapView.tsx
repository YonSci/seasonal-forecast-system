"use client";

import dynamic from "next/dynamic";
import { useLocale, useTranslations } from "next-intl";
import { usePathname, useSearchParams } from "next/navigation";
import { useCallback, useMemo, useState } from "react";
import { LAYER_ORDER, WHOLE_SEASON } from "@/config/site";
import { monthSpan, sharePercent } from "@/lib/format";
import { isObserved, scoresAdded } from "@/lib/kind";
import type { ForecastMeta, Layer, Published } from "@/lib/types";
import { CoordinateForm } from "./CoordinateForm";
import { Legend } from "./Legend";
import { PointPanel } from "./PointPanel";

const PUBLISHED_URL = process.env.NEXT_PUBLIC_PUBLISHED_URL?.replace(/\/$/, "") ?? "";

function Loading() {
  const t = useTranslations("map");
  return (
    <div className="flex h-full items-center justify-center text-muted" aria-live="polite">
      {t("loading")}
    </div>
  );
}

/** The forecast's layers, then the maps of the analogue years shown (phase 9). */
function mapLayers(meta: ForecastMeta): { layers: Record<string, Layer>; order: string[] } {
  const layers: Record<string, Layer> = { ...meta.layers };
  const order: string[] = LAYER_ORDER.filter((k) => k in meta.layers);
  const a = meta.analogues;
  if (a?.available) {
    for (const y of a.shown) {
      if (!y.pmtiles || !y.cog) continue;
      const key = `analogue_${y.year}`;
      layers[key] = {
        variable: "percent_of_normal",
        units: "percent",
        cog: y.cog,
        pmtiles: y.pmtiles,
        breaks: a.breaks,
        colours: a.colours,
        masked_by_skill: false,
        no_reliable_forecast_colour: meta.layers.outlook?.no_reliable_forecast_colour ?? "#C9CFCB",
        min_zoom: y.min_zoom ?? 0,
        max_zoom: y.max_zoom ?? 7,
        tiles: 0,
      };
      order.push(key);
    }
  }
  return { layers, order };
}

// Lazy-loaded so that the page content renders first (methodology, Frontend).
const ForecastMap = dynamic(() => import("./ForecastMap"), { ssr: false, loading: Loading });

export function MapView({
  forecasts,
  outline,
  countryName,
}: {
  forecasts: Published[];
  outline: string | null;
  countryName: string;
}) {
  const t = useTranslations("map");
  const common = useTranslations("common");
  const locale = useLocale();
  const pathname = usePathname();
  const params = useSearchParams();
  const [picked, setPicked] = useState<{ lat: number; lon: number } | null>(null);

  const targets = forecasts.map((f) => f.entry.target);
  const target = targets.includes(params.get("target") ?? "") ? params.get("target")! : targets[0];
  const current = forecasts.find((f) => f.entry.target === target)!;
  const meta = current.meta;
  const observed = isObserved(meta);
  const all = useMemo(() => mapLayers(meta), [meta]);
  const layers = all.order;
  const layer = layers.includes(params.get("layer") ?? "") ? (params.get("layer") as string) : layers[0];

  const choose = useCallback(
    (next: { target?: string; layer?: string }) => {
      const q = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(next)) if (v) q.set(k, v);
      // The browser's own history: the page stays as it is, with no request.
      window.history.replaceState(null, "", `${pathname}?${q.toString()}`);
    },
    [params, pathname],
  );
  const onPick = useCallback((lat: number, lon: number) => setPicked({ lat, lon }), []);

  const targetLabel = (months: number[], key: string, kind?: string) => {
    const span = monthSpan(months, locale, common("to"));
    const named = key === WHOLE_SEASON ? t("wholeSeason", { months: span }) : span;
    return isObserved({ kind }) ? t("targetObserved", { target: named }) : named;
  };
  // An observed target's only layer is its rainfall as a percent of normal.
  const analogueYear = (k: string) => (k.startsWith("analogue_") ? Number(k.slice(9)) : null);
  const layerName = (k: string) => {
    const year = analogueYear(k);
    if (year !== null) return t("layers.analogue", { year });
    return observed && k === "outlook" ? t("layers.observed") : t(`layers.${k}`);
  };
  const preset = meta.thresholds?.presets[layer.replace(/^threshold_/, "")];
  const caption =
    analogueYear(layer) !== null
      ? t("legend.analogue", { year: analogueYear(layer)! })
      : preset
        ? t(`legend.${layer}`, {
            chance: sharePercent(preset.climatological_chance, locale) ?? "",
            first: meta.thresholds!.percentiles_of[0],
            last: meta.thresholds!.percentiles_of[1],
          })
        : undefined;
  const s = meta.category_shares;
  const description = observed
    ? t("descriptionObserved", { country: countryName })
    : t("description", {
        layer: layerName(layer),
        country: countryName,
        forecast: sharePercent(s.below + s.near + s.above, locale) ?? "0%",
        noForecast: sharePercent(s.no_reliable_forecast, locale) ?? "0%",
      });

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_300px]">
      <div className="flex flex-col gap-3">
        <div className="flex flex-wrap items-end gap-4">
          {targets.length > 1 && (
            <label className="text-sm">
              <span className="block text-muted">{t("target")}</span>
              <select
                value={target}
                onChange={(e) => choose({ target: e.target.value })}
                className="mt-1 rounded-md border border-border bg-surface px-2 py-1"
              >
                {forecasts.map((f) => (
                  <option key={f.entry.target} value={f.entry.target}>
                    {targetLabel(f.meta.target_months, f.entry.target, f.meta.kind)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset>
            <legend className="text-sm text-muted">{t("layer")}</legend>
            <div className="mt-1 flex flex-wrap gap-1" role="radiogroup">
              {layers.map((k) => (
                <button
                  key={k}
                  type="button"
                  role="radio"
                  aria-checked={k === layer}
                  onClick={() => choose({ layer: k })}
                  className={`rounded-md border px-3 py-1.5 text-sm ${
                    k === layer
                      ? "border-accent bg-accent text-surface"
                      : "border-border bg-surface hover:border-accent"
                  }`}
                >
                  {layerName(k)}
                </button>
              ))}
            </div>
          </fieldset>
        </div>
        <p className="text-sm text-muted">
          {targets.length === 1 && <>{targetLabel(meta.target_months, target, meta.kind)} · </>}
          {t("tapHint")}
        </p>
        <div className="h-[60vh] min-h-[360px] overflow-hidden rounded-card border border-border lg:h-[70vh]">
          {PUBLISHED_URL === "" ? (
            <div className="flex h-full items-center justify-center p-4 text-muted">{t("notConfigured")}</div>
          ) : (
            <ForecastMap
              meta={meta}
              layers={all.layers}
              order={all.order}
              folderUrl={`${PUBLISHED_URL}/${current.entry.path}`}
              outlineUrl={outline ? `${PUBLISHED_URL}/${outline}` : null}
              layer={layer}
              attribution={t("attribution")}
              label={description}
              picked={picked}
              onPick={onPick}
            />
          )}
        </div>
        <p className="sr-only">{description}</p>
      </div>
      <aside className="flex flex-col gap-4">
        <Legend
          layerKey={layer}
          layer={all.layers[layer]}
          caption={caption}
          observed={observed}
          added={scoresAdded(meta)}
        />
        <CoordinateForm bounds={meta.grid.bounds} onPick={onPick} />
        {picked && (
          <PointPanel
            entry={current.entry}
            lat={picked.lat}
            lon={picked.lon}
            preliminary={meta.preliminary_months}
            thresholds={meta.thresholds}
            added={scoresAdded(meta)}
            onClose={() => setPicked(null)}
          />
        )}
      </aside>
    </div>
  );
}
