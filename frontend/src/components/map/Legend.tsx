"use client";

import { useLocale, useTranslations } from "next-intl";
import { number } from "@/lib/format";
import { displayValue, legendClasses } from "@/lib/legend";
import type { Layer } from "@/lib/types";

/** Hatched grey swatch, drawn as the map draws the cells with no reliable forecast. */
function HatchSwatch({ grey }: { grey: string }) {
  return (
    <svg width="20" height="14" aria-hidden className="shrink-0 rounded-sm">
      <defs>
        <pattern id="legend-hatch" width="8" height="8" patternUnits="userSpaceOnUse">
          <path d="M-2,2 l4,-4 M0,8 l8,-8 M6,10 l4,-4" className="stroke-[var(--color-map-hatch)]" strokeWidth="1" opacity="0.7" />
        </pattern>
      </defs>
      <rect width="20" height="14" fill={grey} />
      <rect width="20" height="14" fill="url(#legend-hatch)" />
    </svg>
  );
}

export function Legend({
  layerKey,
  layer,
  observed = false,
  added = false,
  caption,
}: {
  layerKey: string;
  layer: Layer;
  caption?: string; // a threshold preset or an analogue year: the caption is built by the caller
  observed?: boolean; // a target already complete: nothing is forecast or withheld
  added?: boolean; // skill of what the forecast adds to the months already measured
}) {
  const t = useTranslations("map");
  const locale = useLocale();
  const digits = layer.units === "score" ? 2 : 0;
  const show = (v: number) => number(displayValue(v, layer.units), locale, digits);
  const classes = legendClasses(layer);
  return (
    <figure className="rounded-card border border-border bg-surface p-4">
      <figcaption className="text-sm font-semibold">
        {caption
          ? caption
          : observed && layerKey === "outlook"
          ? t("legend.observed")
          : added && layerKey === "skill"
            ? t("legend.skillAdded")
            : t(`legend.${layerKey}`)}
      </figcaption>
      <ul className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1.5 text-sm sm:grid-cols-3 lg:grid-cols-1">
        {classes.map((c) => (
          <li key={c.colour} className="tabular flex items-center gap-2">
            <span aria-hidden className="inline-block h-3.5 w-5 shrink-0 rounded-sm" style={{ background: c.colour }} />
            <span>
              {c.low === null
                ? t("below", { value: show(c.high!) })
                : c.high === null
                  ? t("above", { value: show(c.low) })
                  : t("between", { low: show(c.low), high: show(c.high) })}
            </span>
          </li>
        ))}
      </ul>
      <ul className="mt-3 space-y-1.5 border-t border-border pt-3 text-sm">
        {layer.masked_by_skill && !observed && (
          <li className="flex items-center gap-2">
            <HatchSwatch grey={layer.no_reliable_forecast_colour} />
            <span>{t("noForecast")}</span>
          </li>
        )}
        <li className="flex items-center gap-2">
          <span aria-hidden className="inline-block h-3.5 w-5 shrink-0 rounded-sm border-[1.5px] border-[var(--color-map-dry-outline)]" />
          <span>{t("outsideSeason")}</span>
        </li>
      </ul>
    </figure>
  );
}
