import { ArrowRight, Map as MapIcon } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { NotPublished } from "@/components/NotPublished";
import { OutlookCard } from "@/components/OutlookCard";
import { StatusBanner } from "@/components/StatusBanner";
import { METHODOLOGY_URL, SITE_NAME } from "@/config/site";
import { issueMonth, monthName, monthSpan, sharePercent } from "@/lib/format";
import { label } from "@/lib/names";
import { isObserved, scoresAdded } from "@/lib/kind";
import { getLatest } from "@/lib/published";

type Props = PageProps<"/[lang]/[country]/[season]">;

async function names(lang: string, country: string, season: string) {
  const t = await getTranslations({ locale: lang, namespace: "names" });
  return { country: label(t, "countries", country), season: label(t, "seasons", season) };
}

export async function generateMetadata({ params }: Props) {
  const { lang, country, season } = await params;
  const latest = await getLatest(country, season);
  if (latest.length === 0) return { title: SITE_NAME };
  const n = await names(lang, country, season);
  const t = await getTranslations({ locale: lang, namespace: "hero" });
  const title = t("title", n);
  const about = await getTranslations({ locale: lang, namespace: "outlook" });
  return { title: `${title} | ${SITE_NAME}`, description: about("explain") };
}

function Section({
  id,
  heading,
  children,
}: {
  id?: string;
  heading: string;
  children: React.ReactNode;
}) {
  return (
    <section id={id} className="scroll-mt-24">
      <h2 className="text-2xl font-semibold sm:text-[28px]">{heading}</h2>
      <div className="mt-3 max-w-prose text-base sm:text-lg">{children}</div>
    </section>
  );
}

export default async function SeasonHome({ params }: Props) {
  const { lang, country, season } = await params;
  setRequestLocale(lang);
  const latest = await getLatest(country, season);
  if (latest.length === 0) return <NotPublished lang={lang} />;

  const [whole, ...parts] = latest;
  const meta = whole.meta;
  const n = await names(lang, country, season);
  const t = await getTranslations({ locale: lang });
  const issued = issueMonth(meta.issue, lang);
  const base = `/${lang}/${country}/${season}/`;
  // Reliability and method come from a forecast: the whole season, unless it
  // is already complete at this issue.
  const forecast = latest.find((p) => !isObserved(p.meta))?.meta;
  const s = (forecast ?? meta).category_shares;
  const reliable = sharePercent(s.below + s.near + s.above, lang) ?? t("outlook.lessThanOne");
  const starts = meta.season_start_months ?? [meta.start_month];
  const sources = meta.data_sources ?? [];
  const [first, last] = forecast?.training_years ?? [0, 0];
  const [refFirst, refLast] = meta.tercile_reference_period;
  // the analogue years of the whole season, when it is still a forecast
  const analogues = isObserved(meta) ? undefined : meta.analogues;
  const steps = forecast
    ? ["step1", "step2", "step3"].filter((k) => t.has(`method.${forecast.model}.${k}`))
    : [];

  return (
    <main className="mx-auto max-w-content px-4">
      {/* Hero */}
      <section className="pt-10 pb-14 lg:pt-16 lg:pb-24">
        <StatusBanner lang={lang} status={meta.status} />
        <h1 className="mt-6 text-[32px] leading-tight font-semibold lg:text-[52px]">
          {t("hero.title", n)}
        </h1>
        <p className="tabular mt-3 text-lg text-muted">{t("hero.issued", { date: issued })}</p>
        <a
          href={`${base}map/`}
          className="mt-6 inline-flex items-center gap-2 rounded-card bg-accent px-5 py-3 font-medium text-surface hover:opacity-90"
        >
          <MapIcon size={18} aria-hidden />
          {t("hero.openMap")}
          <ArrowRight size={18} aria-hidden />
        </a>
      </section>

      <div className="space-y-14 pb-14 lg:space-y-24 lg:pb-24">
        <Section id="outlook" heading={t("outlook.heading")}>
          <div className="grid max-w-none gap-4 lg:grid-cols-2">
            <OutlookCard lang={lang} meta={meta} large />
            {parts.map((p) => (
              <OutlookCard key={p.entry.target} lang={lang} meta={p.meta} large={false} />
            ))}
          </div>
        </Section>

        <Section heading={t("reliable.heading")}>
          <p>
            {forecast && scoresAdded(forecast)
              ? t("reliable.textAdded", {
                  reliable,
                  measured: monthSpan(forecast.observed_months ?? [], lang, t("common.to")),
                  remaining: monthSpan(forecast.forecast_months ?? [], lang, t("common.to")),
                })
              : t("reliable.text", { reliable })}
          </p>
          <p className="mt-3">
            <a className="text-accent underline" href={`${base}map/?layer=skill`}>
              {t("reliable.link")}
            </a>
          </p>
        </Section>

        <Section heading={t("about.heading")}>
          <p>
            {t("about.text", {
              country: n.country,
              first: monthName(starts[0], lang),
              last: monthName(starts[starts.length - 1], lang),
            })}
          </p>
        </Section>

        <Section heading={t("mapsShow.heading")}>
          <dl className="space-y-3">
            {(["outlook", "chances", "thresholds", "reliability", "location"] as const)
              .filter((k) => k !== "thresholds" || forecast?.thresholds)
              .map((k) => (
              <div key={k}>
                <dt className="font-semibold">{t(`mapsShow.${k}`)}</dt>
                <dd className="text-muted">{t(`mapsShow.${k}Text`)}</dd>
              </div>
            ))}
          </dl>
        </Section>

        {analogues?.available && (
          <Section id="analogues" heading={t("analogues.heading")}>
            <p>{t("analogues.intro")}</p>
            <ul className="mt-3 space-y-2">
              {analogues.shown.map((y) => (
                <li key={y.year}>
                  <span className="tabular font-semibold">
                    {t("analogues.year", { year: y.year, category: t(`analogues.${y.country_category}`) })}
                  </span>{" "}
                  <a className="text-accent underline" href={`${base}map/?layer=analogue_${y.year}`}>
                    {t("analogues.see", { year: y.year })}
                  </a>
                </li>
              ))}
            </ul>
            <p className="mt-3">
              {t(analogues.agreement.among_analogues === "agree" ? "analogues.agree" : "analogues.differ")}{" "}
              {analogues.agreement.with_forecast === "agree" && t("analogues.withForecastAgree")}
              {analogues.agreement.with_forecast === "differ" && t("analogues.withForecastDiffer")}
            </p>
            {analogues.label === "illustration_only" && (
              <p className="mt-3 text-muted">{t("analogues.illustration")}</p>
            )}
          </Section>
        )}

        <Section id="data" heading={t("data.heading")}>
          <ul className="list-disc space-y-1 pl-5">
            {sources.map((code) => (
              <li key={code}>{t.has(`data.${code}`) ? t(`data.${code}`) : code}</li>
            ))}
            <li>{t("data.boundary")}</li>
          </ul>
        </Section>

        <Section id="method" heading={t("method.heading")}>
          <ol className="list-decimal space-y-2 pl-5">
            {steps.map((k) => (
              <li key={k}>
                {t(`method.${forecast!.model}.${k}`, {
                  count: last - first + 1,
                  first,
                  last,
                  refFirst,
                  refLast,
                })}
              </li>
            ))}
          </ol>
          <p className="mt-3">
            <a className="text-accent underline" href={METHODOLOGY_URL}>
              {t("method.link")}
            </a>
          </p>
        </Section>
      </div>

      <footer className="border-t border-border py-8 text-sm text-muted">
        <p className="tabular">{t("footer.issued", { date: issued })}</p>
        <p className="mt-2">
          <a className="underline" href={METHODOLOGY_URL}>
            {t("footer.method")}
          </a>
        </p>
        <p className="mt-2">{t("data.boundary")}</p>
        <p className="mt-2">{SITE_NAME}</p>
      </footer>
    </main>
  );
}
