// Number and date formatting. Numbers use the same numerals in every language
// (methodology, Languages). The English version uses the Gregorian calendar;
// the Ethiopian calendar comes with the reviewed Amharic version.

const LATN = "-u-nu-latn";

/** "January 2026" for an issue "2026-01". */
export function issueMonth(issue: string, locale: string): string {
  const [year, month] = issue.split("-").map(Number);
  return new Intl.DateTimeFormat(locale + LATN, {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(year, month - 1, 1)));
}

export function monthName(month: number, locale: string): string {
  return new Intl.DateTimeFormat(locale + LATN, { month: "long", timeZone: "UTC" }).format(
    new Date(Date.UTC(2000, month - 1, 1)),
  );
}

/** "February to May": the first and last month of a target. */
export function monthSpan(months: number[], locale: string, to: string): string {
  const first = monthName(months[0], locale);
  const last = monthName(months[months.length - 1], locale);
  return months.length === 1 ? first : `${first} ${to} ${last}`;
}

/** A share of 0 to 1 as a whole percent; null under one half percent. */
export function sharePercent(share: number, locale: string): string | null {
  if (share > 0 && share < 0.005) return null;
  return new Intl.NumberFormat(locale + LATN, {
    style: "percent",
    maximumFractionDigits: 0,
  }).format(share);
}

/** A number at a fixed number of digits; one that rounds to zero carries no minus sign ("0.00", not "-0.00"). */
export function number(value: number, locale: string, digits = 0): string {
  return new Intl.NumberFormat(locale + LATN, {
    maximumFractionDigits: digits,
    minimumFractionDigits: digits,
    signDisplay: "negative",
  }).format(value);
}

/** "9.13° N", "38.75° E" */
export function latitude(value: number, locale: string): string {
  return `${number(Math.abs(value), locale, 2)}° ${value >= 0 ? "N" : "S"}`;
}

export function longitude(value: number, locale: string): string {
  return `${number(Math.abs(value), locale, 2)}° ${value >= 0 ? "E" : "W"}`;
}
