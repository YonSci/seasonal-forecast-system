import { defineRouting } from "next-intl/routing";

// Languages offered in the menu. A language is offered only after its
// translation has been reviewed (methodology, Languages); English first.
export const routing = defineRouting({
  locales: ["en"],
  defaultLocale: "en",
});

export type Locale = (typeof routing.locales)[number];

export function isLocale(value: string | undefined): value is Locale {
  return routing.locales.includes(value as Locale);
}
