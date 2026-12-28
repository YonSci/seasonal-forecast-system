import { Info } from "lucide-react";
import { getTranslations } from "next-intl/server";

/** Shown on every page of a forecast that is not an issued one. */
export async function StatusBanner({ lang, status }: { lang: string; status: string }) {
  if (status !== "demonstration") return null;
  const t = await getTranslations({ locale: lang, namespace: "status" });
  return (
    <p
      role="note"
      className="flex items-start gap-2 rounded-card border border-drier/40 bg-surface px-4 py-3 text-sm"
    >
      <Info size={18} aria-hidden className="mt-0.5 shrink-0 text-drier" />
      <span>{t("demonstration")}</span>
    </p>
  );
}
