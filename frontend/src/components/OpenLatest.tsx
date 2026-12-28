"use client";

import { useEffect } from "react";
import { homePath, readChoice, type Remembered } from "@/lib/choice";

/**
 * Sends the reader to the outlook they chose last, if it is still published,
 * else to the first one (methodology: the site opens on the season currently
 * forecast for the country the reader chose last).
 */
export function OpenLatest({
  options,
  lang,
}: {
  options: Remembered[];
  lang?: string;
}) {
  useEffect(() => {
    if (options.length === 0) return;
    const last = readChoice();
    const pool = lang ? options.filter((o) => o.lang === lang) : options;
    const same = (o: Remembered) =>
      last !== null &&
      o.country === last.country &&
      o.lang === (lang ?? last.lang) &&
      o.season === last.season;
    const sameCountry = (o: Remembered) => last !== null && o.country === last.country;
    const target = pool.find(same) ?? pool.find(sameCountry) ?? pool[0];
    if (target) window.location.replace(homePath(target));
  }, [options, lang]);
  return null;
}
