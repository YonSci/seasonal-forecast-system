import { setRequestLocale } from "next-intl/server";
import { Document } from "@/components/Document";
import { routing } from "@/i18n/routing";

// The address "/" only forwards the reader; it is rendered in the default language.
export const metadata = { icons: { icon: "/favicon.svg" } };

export default function RootLayout({ children }: LayoutProps<"/">) {
  setRequestLocale(routing.defaultLocale);
  return <Document lang={routing.defaultLocale}>{children}</Document>;
}
