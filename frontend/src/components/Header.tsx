"use client";

import { Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useId, useState } from "react";
import { SITE_NAME } from "@/config/site";
import { routing } from "@/i18n/routing";
import { saveChoice } from "@/lib/choice";
import { label } from "@/lib/names";

type Choice = { country: string; season: string };

function Menu({
  label: text,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-center gap-1">
      <label htmlFor={id} className="sr-only">
        {text}
      </label>
      <select
        id={id}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={options.length < 2}
        className="rounded-md border border-border bg-surface px-2 py-1 text-sm disabled:opacity-100"
      >
        {options.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function ThemeSwitch() {
  const t = useTranslations("header");
  const [theme, setTheme] = useState<"light" | "dark" | null>(null);
  useEffect(() => {
    const current = document.documentElement.getAttribute("data-theme");
    // The inline script set the theme before React loaded; read it once.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTheme(current === "dark" ? "dark" : "light");
  }, []);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      onClick={() => {
        document.documentElement.setAttribute("data-theme", next);
        try {
          localStorage.setItem("theme", next);
        } catch {
          // storage unavailable: the theme holds for this page only
        }
        setTheme(next);
      }}
      aria-label={next === "dark" ? t("themeToDark") : t("themeToLight")}
      className="rounded-md p-2 text-muted hover:text-text"
    >
      {theme === "dark" ? <Sun size={18} aria-hidden /> : <Moon size={18} aria-hidden />}
    </button>
  );
}

export function Header({
  lang,
  country,
  season,
  choices,
}: {
  lang: string;
  country: string;
  season: string;
  choices: Choice[];
}) {
  const t = useTranslations("header");
  const names = useTranslations("names");
  const pathname = usePathname();
  const router = useRouter();
  const onMap = /\/map\/?$/.test(pathname ?? "");
  const base = `/${lang}/${country}/${season}/`;

  useEffect(() => {
    saveChoice({ lang, country, season });
  }, [lang, country, season]);

  const go = (l: string, c: string, s: string) => {
    router.push(`/${l}/${c}/${s}/${onMap ? "map/" : ""}`);
  };
  const countries = [...new Set(choices.map((c) => c.country))];
  const seasons = choices.filter((c) => c.country === country).map((c) => c.season);

  return (
    <header className="sticky top-0 z-20 border-b border-border bg-surface/95 backdrop-blur">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:absolute focus:left-2 focus:top-2 focus:rounded focus:bg-surface focus:px-3 focus:py-2"
      >
        {t("skip")}
      </a>
      <div className="mx-auto flex max-w-content flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <a href={base} className="mr-auto text-base font-semibold">
          {SITE_NAME}
        </a>
        <nav aria-label={t("nav")} className="flex gap-4 text-sm">
          <a href={`${base}#outlook`} className="hover:text-accent">
            {t("outlook")}
          </a>
          <a href={`${base}map/`} className="hover:text-accent" aria-current={onMap ? "page" : undefined}>
            {t("maps")}
          </a>
          <a
            href={`${base}scorecard/`}
            className="hover:text-accent"
            aria-current={/\/scorecard\/?$/.test(pathname ?? "") ? "page" : undefined}
          >
            {t("scorecard")}
          </a>
          <a href={`${base}#method`} className="hover:text-accent">
            {t("method")}
          </a>
          <a href={`${base}#data`} className="hover:text-accent">
            {t("data")}
          </a>
        </nav>
        <div className="flex flex-wrap items-center gap-2">
          <Menu
            label={t("country")}
            value={country}
            options={countries.map((c) => ({ value: c, label: label(names, "countries", c) }))}
            onChange={(c) => {
              const first = choices.find((x) => x.country === c);
              if (first) go(lang, c, first.season);
            }}
          />
          <Menu
            label={t("season")}
            value={season}
            options={seasons.map((s) => ({ value: s, label: label(names, "seasons", s) }))}
            onChange={(s) => go(lang, country, s)}
          />
          <Menu
            label={t("language")}
            value={lang}
            options={routing.locales.map((l) => ({ value: l, label: label(names, "languages", l) }))}
            onChange={(l) => go(l, country, season)}
          />
          <ThemeSwitch />
        </div>
      </div>
    </header>
  );
}
