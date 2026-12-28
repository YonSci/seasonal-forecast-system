import { setRequestLocale } from "next-intl/server";
import { Header } from "@/components/Header";
import { routing } from "@/i18n/routing";
import { getChoices, NOTHING } from "@/lib/published";

export const dynamicParams = false;

export async function generateStaticParams() {
  const choices = await getChoices();
  const found = choices.length > 0 ? choices : [NOTHING];
  return routing.locales.flatMap((lang) => found.map((c) => ({ lang, ...c })));
}

export default async function SeasonLayout({
  children,
  params,
}: LayoutProps<"/[lang]/[country]/[season]">) {
  const { lang, country, season } = await params;
  setRequestLocale(lang);
  const choices = await getChoices();
  return (
    <>
      <Header lang={lang} country={country} season={season} choices={choices} />
      <div id="content">{children}</div>
    </>
  );
}
