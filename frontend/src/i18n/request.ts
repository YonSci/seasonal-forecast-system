import { getRequestConfig } from "next-intl/server";
import { isLocale, routing } from "./routing";

// Every page calls setRequestLocale, so the pages stay static.
export default getRequestConfig(async ({ locale, requestLocale }) => {
  const requested = locale ?? (await requestLocale);
  const chosen = isLocale(requested) ? requested : routing.defaultLocale;
  return {
    locale: chosen,
    messages: (await import(`../../messages/${chosen}.json`)).default,
    timeZone: "UTC",
  };
});
