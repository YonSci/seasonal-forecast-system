import { getTranslations, setRequestLocale } from "next-intl/server";
import { Suspense } from "react";
import { MapView } from "@/components/map/MapView";
import { NotPublished } from "@/components/NotPublished";
import { StatusBanner } from "@/components/StatusBanner";
import { SITE_NAME } from "@/config/site";
import { issueMonth } from "@/lib/format";
import { label } from "@/lib/names";
import { getLatest, getOutline } from "@/lib/published";

type Props = PageProps<"/[lang]/[country]/[season]/map">;

async function title(lang: string, country: string, season: string) {
  const names = await getTranslations({ locale: lang, namespace: "names" });
  const t = await getTranslations({ locale: lang, namespace: "map" });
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

export default async function MapPage({ params }: Props) {
  const { lang, country, season } = await params;
  setRequestLocale(lang);
  const forecasts = await getLatest(country, season);
  if (forecasts.length === 0) return <NotPublished lang={lang} />;
  const meta = forecasts[0].meta;
  const t = await getTranslations({ locale: lang, namespace: "map" });
  const names = await getTranslations({ locale: lang, namespace: "names" });

  return (
    <main className="mx-auto max-w-content px-4 py-6">
      <StatusBanner lang={lang} status={meta.status} />
      <h1 className="mt-4 text-2xl font-semibold sm:text-[28px]">{await title(lang, country, season)}</h1>
      <p className="tabular mt-1 text-muted">{t("issued", { date: issueMonth(meta.issue, lang) })}</p>
      <div className="mt-4">
        <Suspense>
          <MapView
            forecasts={forecasts}
            outline={await getOutline(country)}
            countryName={label(names, "countries", country)}
          />
        </Suspense>
      </div>
      <p className="mt-6">
        <a className="text-accent underline" href={`/${lang}/${country}/${season}/`}>
          {t("back")}
        </a>
      </p>
    </main>
  );
}
