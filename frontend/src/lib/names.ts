// Display names of codes come from the translation files. A code with no
// entry yet is shown as itself rather than breaking the page.

type Translator = {
  (key: string): string;
  has(key: string): boolean;
};

export function label(t: Translator, group: string, code: string): string {
  const key = `${group}.${code}`;
  return t.has(key) ? t(key) : code;
}
