import { getTranslations } from "next-intl/server";

export async function NotPublished({ lang }: { lang: string }) {
  const t = await getTranslations({ locale: lang, namespace: "status" });
  return (
    <main className="mx-auto max-w-content px-4 py-14">
      <h1 className="text-2xl font-semibold">{t("notPublished")}</h1>
      <p className="mt-2 text-muted">{t("notPublishedHint")}</p>
    </main>
  );
}
