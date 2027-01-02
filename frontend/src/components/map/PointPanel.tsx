"use client";

// Values of one place, from the API: the only thing the browser asks it for.

import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";
import { latitude, longitude, monthSpan, number } from "@/lib/format";
import type {
  CatalogEntry,
  PointResponse,
  PointValues,
  ThresholdResponse,
  Thresholds,
} from "@/lib/types";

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

async function fetchThreshold(
  entry: CatalogEntry,
  lat: number,
  lon: number,
  mm: number,
  event: string,
): Promise<ThresholdResponse> {
  const url =
    `${API_URL}/v1/forecasts/${entry.domain}/${entry.season}/${entry.issue}/${entry.target}` +
    `/threshold?lat=${lat.toFixed(4)}&lon=${lon.toFixed(4)}&mm=${mm}&event=${event}`;
  const response = await fetch(url);
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as ThresholdResponse;
}

/** The preset chances at the place, where the preset's own skill allows them. */
function Presets({ thresholds, values }: { thresholds: Thresholds; values: PointValues }) {
  const t = useTranslations("point");
  const locale = useLocale();
  const rows = Object.entries(thresholds.presets).map(([key, p]) => {
    const chance = values[p.chance];
    const amount = values[p.threshold_mm];
    return (
      <Row
        key={key}
        name={t(`presets.${key}`, { mm: amount == null ? "–" : number(amount, locale) })}
        value={chance == null ? t("presetWithheld") : `${number(chance * 100, locale)}%`}
      />
    );
  });
  return (
    <div className="mt-2 border-t border-border pt-2">
      <p className="font-semibold">{t("presetsHeading")}</p>
      <dl className="mt-1">{rows}</dl>
    </div>
  );
}

/** A custom amount: the API reads the chance from the stored parameters. */
function CustomThreshold({ entry, lat, lon }: { entry: CatalogEntry; lat: number; lon: number }) {
  const t = useTranslations("point");
  const locale = useLocale();
  const id = useId();
  const [mm, setMm] = useState("");
  const [event, setEvent] = useState<"below" | "above">("below");
  const [asked, setAsked] = useState<{ mm: number; event: string } | null>(null);
  const query = useQuery({
    queryKey: ["threshold", entry.path, lat.toFixed(4), lon.toFixed(4), asked?.mm, asked?.event],
    queryFn: () => fetchThreshold(entry, lat, lon, asked!.mm, asked!.event),
    enabled: asked !== null && API_URL !== "",
  });
  let answer: React.ReactNode = null;
  if (asked && query.isPending) answer = <p aria-live="polite">{t("loading")}</p>;
  else if (asked && query.isError) answer = <p role="alert">{t("failed")}</p>;
  else if (asked && query.data) {
    const r = query.data;
    const o = r.offered_mm;
    if (r.chance !== null) {
      answer = (
        <p className="font-semibold" aria-live="polite">
          {t(asked.event === "below" ? "customBelow" : "customAbove", {
            chance: `${number(r.chance * 100, locale)}%`,
            mm: number(asked.mm, locale),
          })}
        </p>
      );
    } else if (r.status === "threshold_too_rare" && o && o.lowest != null && o.highest != null) {
      answer = <p>{t("customTooRare", { low: number(o.lowest, locale), high: number(o.highest, locale) })}</p>;
    } else answer = <p>{t("customWithheld")}</p>;
  }
  return (
    <form
      className="mt-2 border-t border-border pt-2"
      onSubmit={(e) => {
        e.preventDefault();
        const value = Number(mm);
        if (Number.isFinite(value) && value >= 0) setAsked({ mm: value, event });
      }}
    >
      <p className="font-semibold">{t("customHeading")}</p>
      <div className="mt-1 flex flex-wrap items-end gap-2">
        <label htmlFor={`${id}-event`} className="sr-only">
          {t("customEvent")}
        </label>
        <select
          id={`${id}-event`}
          value={event}
          onChange={(e) => setEvent(e.target.value as "below" | "above")}
          className="rounded-md border border-border bg-surface px-2 py-1"
        >
          <option value="below">{t("customLess")}</option>
          <option value="above">{t("customMore")}</option>
        </select>
        <label htmlFor={`${id}-mm`} className="sr-only">
          {t("customAmount")}
        </label>
        <input
          id={`${id}-mm`}
          inputMode="decimal"
          value={mm}
          onChange={(e) => setMm(e.target.value)}
          className="tabular w-24 rounded-md border border-border bg-surface px-2 py-1"
          placeholder="mm"
        />
        <button type="submit" className="rounded-md border border-accent px-3 py-1 text-accent">
          {t("customAsk")}
        </button>
      </div>
      <div className="mt-2">{answer}</div>
      <p className="mt-1 text-muted">{t("customNote")}</p>
    </form>
  );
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
  thresholds,
  onClose,
}: {
  thresholds?: Thresholds; // a multi-system forecast: presets and the custom amount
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
          {thresholds && <Presets thresholds={thresholds} values={v} />}
          {thresholds && p.status === "forecast" && <CustomThreshold entry={entry} lat={lat} lon={lon} />}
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
