import { CloudDrizzle, CloudRain, Cloudy } from "lucide-react";
import { getTranslations } from "next-intl/server";
import { WHOLE_SEASON } from "@/config/site";
import { monthSpan, sharePercent } from "@/lib/format";
import { isObserved } from "@/lib/kind";
import type { ForecastMeta } from "@/lib/types";

type Row = {
  key: string;
  share: number;
  fill: string; // a theme token utility
  icon?: typeof CloudRain;
};

/**
 * The share of the country where each outcome is most likely, in words and a
 * bar; for a target already complete, the share where each outcome happened.
 */
export async function OutlookCard({
  lang,
  meta,
  large,
}: {
  lang: string;
  meta: ForecastMeta;
  large: boolean;
}) {
  const t = await getTranslations({ locale: lang, namespace: "outlook" });
  const common = await getTranslations({ locale: lang, namespace: "common" });
  const s = meta.category_shares;
  const observed = isObserved(meta);
  const rows: Row[] = [
    { key: "drier", share: s.below, fill: "bg-drier", icon: CloudDrizzle },
    { key: "normal", share: s.near, fill: "bg-normal", icon: Cloudy },
    { key: "wetter", share: s.above, fill: "bg-wetter", icon: CloudRain },
  ];
  if (!observed) {
    rows.push({ key: "noForecast", share: s.no_reliable_forecast, fill: "bg-no-forecast" });
  }
  if (s.outside_season > 0) {
    rows.push({ key: "outsideSeason", share: s.outside_season, fill: "bg-transparent" });
  }
  const months = monthSpan(meta.target_months, lang, common("to"));
  const named = meta.target === WHOLE_SEASON ? t("wholeSeason", { months }) : t("subSeason", { months });
  const title = observed ? t("observedTitle", { title: named }) : named;
  const past = meta.observed_months ?? [];
  const preliminary = meta.preliminary_months ?? [];
  const percent = (v: number) => sharePercent(v, lang) ?? t("lessThanOne");

  return (
    <article className="rounded-card border border-border bg-surface p-5">
      <h3 className={large ? "text-xl font-semibold" : "text-lg font-semibold"}>{title}</h3>
      <p className="mt-1 text-sm text-muted">{observed ? t("explainObserved") : t("explain")}</p>
      {!observed && past.length > 0 && (
        <p className="mt-1 text-sm text-muted">
          {t("includesObserved", { months: monthSpan(past, lang, common("to")) })}
        </p>
      )}
      {preliminary.length > 0 && (
        <p className="mt-1 text-sm text-muted">
          {t("preliminary", { months: monthSpan(preliminary, lang, common("to")) })}
        </p>
      )}
      <div className="mt-4 flex h-3 w-full gap-0.5 overflow-hidden rounded-full" aria-hidden>
        {rows
          .filter((r) => r.share > 0)
          .map((r) => (
            <span
              key={r.key}
              className={`${r.fill} h-full ${r.key === "outsideSeason" ? "border border-muted" : ""}`}
              style={{ width: `${r.share * 100}%` }}
            />
          ))}
      </div>
      <ul className="mt-4 space-y-2">
        {rows.map((r) => {
          const Icon = r.icon;
          return (
            <li key={r.key} className="flex items-center gap-3">
              <span
                aria-hidden
                className={`${r.fill} inline-block size-3 shrink-0 rounded-sm ${r.key === "outsideSeason" ? "border border-muted" : ""}`}
              />
              {Icon ? <Icon size={18} aria-hidden className="shrink-0 text-muted" /> : <span className="w-[18px]" />}
              <span className="flex-1">{t(r.key)}</span>
              <span className="tabular font-medium">{percent(r.share)}</span>
            </li>
          );
        })}
      </ul>
    </article>
  );
}
