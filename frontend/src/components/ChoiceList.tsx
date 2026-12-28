import { getTranslations } from "next-intl/server";
import type { Choice } from "@/lib/published";
import { label } from "@/lib/names";

/** Links to every published outlook: the fallback when the page cannot forward. */
export async function ChoiceList({
  lang,
  choices,
  heading,
}: {
  lang: string;
  choices: Choice[];
  heading: string;
}) {
  const t = await getTranslations({ locale: lang, namespace: "names" });
  return (
    <nav aria-label={heading} className="mt-6">
      <h2 className="text-lg font-semibold">{heading}</h2>
      <ul className="mt-2 space-y-1">
        {choices.map((c) => (
          <li key={`${c.country}/${c.season}`}>
            <a className="text-accent underline" href={`/${lang}/${c.country}/${c.season}/`}>
              {label(t, "countries", c.country)}, {label(t, "seasons", c.season)}
            </a>
          </li>
        ))}
      </ul>
    </nav>
  );
}
