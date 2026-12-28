import type { ReactNode } from "react";
import { inter, notoEthiopic } from "@/app/fonts";
import "@/app/globals.css";

// Sets the theme before the first paint: the saved choice, else the device's.
const THEME_SCRIPT = `(function(){try{var t=localStorage.getItem("theme");if(t!=="light"&&t!=="dark"){t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light"}document.documentElement.setAttribute("data-theme",t)}catch(e){}})()`;

/** The html and body shared by the two root layouts. */
export function Document({ lang, children }: { lang: string; children: ReactNode }) {
  return (
    <html
      lang={lang}
      data-theme="light"
      className={`${inter.variable} ${notoEthiopic.variable} antialiased`}
      suppressHydrationWarning
    >
      {/* This component is the root layouts' html, so its head is the document head. */}
      {/* eslint-disable-next-line @next/next/no-head-element */}
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body className="min-h-dvh bg-bg text-text">{children}</body>
    </html>
  );
}
