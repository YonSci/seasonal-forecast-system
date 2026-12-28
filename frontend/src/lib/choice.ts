// The reader's last choice of language, country and season, remembered on the
// device (methodology, Choosing country, season and language).

export type Remembered = { lang: string; country: string; season: string };

const KEY = "seasonal.choice";

export function readChoice(): Remembered | null {
  try {
    const value = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (value && typeof value.lang === "string" && typeof value.country === "string") {
      return value as Remembered;
    }
  } catch {
    // storage unavailable or unreadable: no remembered choice
  }
  return null;
}

export function saveChoice(choice: Remembered): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(choice));
  } catch {
    // storage unavailable: the choice is simply not remembered
  }
}

export function homePath(c: Remembered): string {
  return `/${c.lang}/${c.country}/${c.season}/`;
}
