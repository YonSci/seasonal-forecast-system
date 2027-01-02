import { getTranslations, setRequestLocale } from "next-intl/server";
import { NotPublished } from "@/components/NotPublished";
import { ComparisonMaps, type Comparison } from "@/components/map/ComparisonMaps";
import { SITE_NAME, WHOLE_SEASON } from "@/config/site";
import { issueMonth, monthSpan, number, sharePercent } from "@/lib/format";
import { label } from "@/lib/names";
import { getLatest, getMetaAt, getOutline, getScorecard } from "@/lib/published";
import type { Scorecard } from "@/lib/types";

// The public scorecard (methodology, Public scorecard): the issued record and
// the demonstration record, always apart (decision of 2027-01-02).

type Props = PageProps<"/[lang]/[country]/[season]/scorecard">;

async function title(lang: string, country: string, season: string) {
  const names = await getTranslations({ locale: lang, namespace: "names" });
  const t = await getTranslations({ locale: lang, namespace: "scorecard" });
  return t("title", {
    country: label(names, "countries", country),
    season: label(names, "seasons", season),
  });
}

export async function generateMetadata({ params }: Props) {
  const { lang, country, season } = await params;
  if ((await getLatest(country, season)).length === 0) return { title: SITE_NAME };
  return { title: `${await title(lang, country, season)} | ${SITE_NAME}` };
}

/** The scored forecasts with an observed category map: the pairs of maps to compare. */
async function comparisons(
  lang: string,
  card: Scorecard,
  target: (key: string, months: number[]) => string,
): Promise<Comparison[]> {
  const t = await getTranslations({ locale: lang, namespace: "scorecard" });
  const scored = card.entries.filter((e) => e.scores.scored && e.observed?.category_pmtiles);
  return Promise.all(
    scored.map(async (e) => {
      const meta = await getMetaAt(e.forecast_path);
      const part = target(e.target, e.target_months);
      const issue = issueMonth(e.issue, lang);
      return {
        key: `${e.issue}/${e.target}`,
        name: `${issue}: ${part}`,
        forecastLabel: t("forecastMapLabel", { issue, target: part }),
        observedLabel: t("observedMapLabel", { year: e.season_year, target: part }),
        folder: e.forecast_path,
        meta: { grid: meta.grid, status_geojson: meta.status_geojson },
        outlook: meta.layers.outlook,
        observed: {
          pmtiles: e.observed!.category_pmtiles,
          colours: e.observed!.category_colours,
          minZoom: e.observed!.min_zoom,
          maxZoom: e.observed!.max_zoom,
        },
      };
    }),
  );
}

async function Record({
  lang,
  card,
  outline,
}: {
  lang: string;
  card: Scorecard;
  outline: string | null;
}) {
  const t = await getTranslations({ locale: lang, namespace: "scorecard" });
  const map = await getTranslations({ locale: lang, namespace: "map" });
  const common = await getTranslations({ locale: lang, namespace: "common" });
  const run = card.running;
  const below = run.reliability?.below.filter((r) => r.n > 0) ?? [];
  const target = (key: string, months: number[]) => {
    const span = monthSpan(months, lang, common("to"));
    return key === WHOLE_SEASON ? map("wholeSeason", { months: span }) : span;
  };
  const pairs = await comparisons(lang, card, target);
  return (
    <div className="space-y-6">
      {(run.by_season_year ?? []).map((y) => (
        <p key={y.season_year} className="max-w-prose text-lg">
          {t("summary", {
            year: y.season_year,
            share: sharePercent(y.share_most_likely_occurred, lang) ?? "0%",
          })}
        </p>
      ))}
      {card.waiting_for_final_chirps.length > 0 && (
        <p className="text-muted">{t("waiting", { count: card.waiting_for_final_chirps.length })}</p>
      )}
      {card.entries.length > 0 && (
        <div className="overflow-x-auto">
          <table className="tabular w-full min-w-[480px] text-left text-sm">
            <caption className="mb-2 text-left font-semibold">{t("table")}</caption>
            <thead className="text-muted">
              <tr className="border-b border-border">
                <th className="py-2 pr-4 font-normal">{t("issue")}</th>
                <th className="py-2 pr-4 font-normal">{t("target")}</th>
                <th className="py-2 pr-4 text-right font-normal">{t("share")}</th>
                <th className="py-2 text-right font-normal">{t("rpss")}</th>
              </tr>
            </thead>
            <tbody>
              {card.entries.map((e) => (
                <tr key={`${e.issue}/${e.target}`} className="border-b border-border">
                  <td className="py-2 pr-4">{issueMonth(e.issue, lang)}</td>
                  <td className="py-2 pr-4">{target(e.target, e.target_months)}</td>
                  <td className="py-2 pr-4 text-right">
                    {e.scores.scored
                      ? sharePercent(e.scores.share_most_likely_occurred ?? 0, lang)
                      : t("notScored")}
                  </td>
                  <td className="py-2 text-right">
                    {e.scores.scored ? number(e.scores.rpss ?? 0, lang, 2) : "–"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="mt-2 text-sm text-muted">{t("rpssNote")}</p>
        </div>
      )}
      {pairs.length > 0 && <ComparisonMaps items={pairs} outline={outline} />}
      {below.length > 0 && (
        <div className="overflow-x-auto">
          <h3 className="font-semibold">{t("reliability")}</h3>
          <p className="mt-1 text-sm">{t("reliabilityText")}</p>
          <table className="tabular mt-2 w-full min-w-[360px] text-left text-sm">
            <thead className="text-muted">
              <tr className="border-b border-border">
                <th className="py-2 pr-4 font-normal">{t("chanceGiven")}</th>
                <th className="py-2 pr-4 text-right font-normal">{t("happened")}</th>
                <th className="py-2 text-right font-normal">{t("places")}</th>
              </tr>
            </thead>
            <tbody>
              {below.map((r) => (
                <tr key={r.low} className="border-b border-border">
                  <td className="py-2 pr-4">
                    {map("between", {
                      low: `${number(r.low * 100, lang)}%`,
                      high: `${number(r.high * 100, lang)}%`,
                    })}
                  </td>
                  <td className="py-2 pr-4 text-right">
                    {sharePercent(r.observed_frequency ?? 0, lang) ?? "0%"}
                  </td>
                  <td className="py-2 text-right">{number(r.n, lang)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default async function ScorecardPage({ params }: Props) {
  const { lang, country, season } = await params;
  setRequestLocale(lang);
  if ((await getLatest(country, season)).length === 0) return <NotPublished lang={lang} />;
  const t = await getTranslations({ locale: lang, namespace: "scorecard" });
  const issued = await getScorecard(country, season, "issued");
  const demo = await getScorecard(country, season, "demonstration");
  const outline = await getOutline(country);

  return (
    <main className="mx-auto max-w-content px-4 py-6">
      <h1 className="text-2xl font-semibold sm:text-[28px]">{await title(lang, country, season)}</h1>
      <p className="mt-3 max-w-prose">{t("intro")}</p>

      <section className="mt-10">
        <h2 className="text-xl font-semibold">{t("issuedHeading")}</h2>
        <div className="mt-3">
          {issued && issued.entries.length > 0 ? (
            <Record lang={lang} card={issued} outline={outline} />
          ) : (
            <p>{t("issuedNone")}</p>
          )}
        </div>
      </section>

      {demo && demo.entries.length > 0 && (
        <section className="mt-12 rounded-card border border-drier/40 p-4">
          <h2 className="text-xl font-semibold">{t("demoHeading")}</h2>
          <p className="mt-2 text-sm">{t("demoNote")}</p>
          <div className="mt-4">
            <Record lang={lang} card={demo} outline={outline} />
          </div>
        </section>
      )}
    </main>
  );
}
