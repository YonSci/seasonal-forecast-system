import { getTranslations, setRequestLocale } from "next-intl/server";
import { ChoiceList } from "@/components/ChoiceList";
import { OpenLatest } from "@/components/OpenLatest";
import { SITE_NAME } from "@/config/site";
import { routing } from "@/i18n/routing";
import { getChoices } from "@/lib/published";

export const metadata = { title: SITE_NAME };

export default async function Root() {
  const lang = routing.defaultLocale;
  setRequestLocale(lang);
  const t = await getTranslations({ locale: lang, namespace: "status" });
  const choices = await getChoices();
  const options = routing.locales.flatMap((l) => choices.map((c) => ({ lang: l, ...c })));
  return (
    <main className="mx-auto max-w-content px-4 py-14">
      <OpenLatest options={options} />
      {options.length === 0 ? (
        <>
          <h1 className="text-2xl font-semibold">{t("notPublished")}</h1>
          <p className="mt-2 text-muted">{t("notPublishedHint")}</p>
        </>
      ) : (
        <>
          <p className="text-muted" aria-live="polite">
            {t("redirecting")}
          </p>
          <ChoiceList lang={lang} choices={choices} heading={t("choose")} />
        </>
      )}
    </main>
  );
}
