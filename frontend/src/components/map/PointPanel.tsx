"use client";

// Values of one place, from the API: the only thing the browser asks it for.

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { latitude, longitude, monthSpan, number } from "@/lib/format";
import type { CatalogEntry, PointResponse } from "@/lib/types";

const API_URL = process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") ?? "";

async function fetchPoint(entry: CatalogEntry, lat: number, lon: number): Promise<PointResponse> {
  const url =
    `${API_URL}/v1/forecasts/${entry.domain}/${entry.season}/${entry.issue}/${entry.target}` +
    `/point?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}`;
  const response = await fetch(url);
  if (response.status === 404) {
    const body = await response.json().catch(() => null);
    if (body?.detail === "outside_grid") {
      return { status: "outside_country", cell: { lat, lon }, values: null };
    }
  }
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as PointResponse;
}

function Row({ name, value }: { name: string; value: string }) {
  return (
    <div className="flex justify-between gap-4 py-1">
      <dt className="text-muted">{name}</dt>
      <dd className="tabular text-right font-medium">{value}</dd>
    </div>
  );
}

export function PointPanel({
  entry,
  lat,
  lon,
  preliminary = [],
  added = false,
  onClose,
}: {
  entry: CatalogEntry;
  lat: number;
  lon: number;
  preliminary?: number[]; // observed months of this forecast from preliminary rainfall
  added?: boolean; // skill of what the forecast adds to the months already measured
  onClose: () => void;
}) {
  const t = useTranslations("point");
  const common = useTranslations("common");
  const locale = useLocale();
  const query = useQuery({
    queryKey: ["point", entry.path, lat.toFixed(4), lon.toFixed(4)],
    queryFn: () => fetchPoint(entry, lat, lon),
    enabled: API_URL !== "",
  });
  const pct = (v: number | null) => (v === null ? "–" : `${number(v * 100, locale)}%`);

  let body: React.ReactNode;
  if (API_URL === "") body = <p>{t("notConfigured")}</p>;
  else if (query.isPending) body = <p aria-live="polite">{t("loading")}</p>;
  else if (query.isError) body = <p role="alert">{t("failed")}</p>;
  else {
    const p = query.data;
    const v = p.values;
    if (p.status === "outside_country") body = <p>{t("outsideCountry")}</p>;
    else if (p.status === "outside_season") body = <p>{t("outsideSeason")}</p>;
    else if (v === null) body = <p>{t("failed")}</p>;
    else if (p.status === "observed") {
      // a target already complete at the issue: what fell, not a forecast
      const category = { below: t("drier"), near: t("normal"), above: t("wetter") }[p.observed_category ?? ""];
      body = (
        <>
          {category && <p className="font-semibold">{t("observedCategory", { category })}</p>}
          <dl className="mt-2">
            <Row
              name={t("observedRain")}
              value={
                v.percent_of_normal == null || v.observed_mm == null
                  ? "–"
                  : t("outlookValue", {
                      percent: `${number(v.percent_of_normal, locale)}%`,
                      median: number(v.observed_mm, locale),
                    })
              }
            />
            <Row name={t("normalRain")} value={v.normal_mm === null ? "–" : t("normalValue", { value: number(v.normal_mm, locale) })} />
            <Row
              name={t("range")}
              value={
                v.tercile_lower_mm === null || v.tercile_upper_mm === null
                  ? "–"
                  : t("rangeValue", { low: number(v.tercile_lower_mm, locale), high: number(v.tercile_upper_mm, locale) })
              }
            />
          </dl>
        </>
      );
    } else {
      const skill = v.rpss == null ? "–" : number(v.rpss, locale, 2);
      const normal = v.normal_mm === null ? "–" : t("normalValue", { value: number(v.normal_mm, locale) });
      const range =
        v.tercile_lower_mm === null || v.tercile_upper_mm === null
          ? "–"
          : t("rangeValue", {
              low: number(v.tercile_lower_mm, locale),
              high: number(v.tercile_upper_mm, locale),
            });
      const category = { below: t("drier"), near: t("normal"), above: t("wetter") }[p.most_likely ?? ""];
      body = (
        <>
          {p.status === "no_reliable_forecast" ? (
            <p>{t(added ? "noForecastAdded" : "noForecast")}</p>
          ) : (
            <>
              {category && <p className="font-semibold">{t("mostLikely", { category })}</p>}
              <dl className="mt-2">
                <Row name={t("drier")} value={pct(v.prob_below)} />
                <Row name={t("normal")} value={pct(v.prob_near)} />
                <Row name={t("wetter")} value={pct(v.prob_above)} />
                <Row
                  name={t("outlook")}
                  value={
                    v.percent_of_normal === null || v.median_mm === null
                      ? "–"
                      : t("outlookValue", {
                          percent: `${number(v.percent_of_normal, locale)}%`,
                          median: number(v.median_mm, locale),
                        })
                  }
                />
              </dl>
            </>
          )}
          <dl className="mt-2 border-t border-border pt-2">
            {v.observed_part_mm != null && (
              <Row name={t("observedPart")} value={t("normalValue", { value: number(v.observed_part_mm, locale) })} />
            )}
            <Row name={t("normalRain")} value={normal} />
            <Row name={t("range")} value={range} />
            <Row name={t(added ? "skillAdded" : "skill")} value={skill} />
          </dl>
        </>
      );
    }
  }

  return (
    <section aria-label={t("heading", { lat: latitude(lat, locale), lon: longitude(lon, locale) })} className="rounded-card border border-border bg-surface p-4 text-sm">
      <div className="flex items-start justify-between gap-2">
        <h2 className="tabular font-semibold">
          {t("heading", { lat: latitude(lat, locale), lon: longitude(lon, locale) })}
        </h2>
        <button type="button" onClick={onClose} aria-label={t("close")} className="rounded p-1 text-muted hover:text-text">
          <X size={16} aria-hidden />
        </button>
      </div>
      <div className="mt-2">{body}</div>
      {preliminary.length > 0 && query.data && ["observed", "forecast", "no_reliable_forecast"].includes(query.data.status) && (
        <p className="mt-2 text-muted">{t("preliminary", { months: monthSpan(preliminary, locale, common("to")) })}</p>
      )}
    </section>
  );
}
