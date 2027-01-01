"use client";

import { useLocale, useTranslations } from "next-intl";
import { useId, useState } from "react";
import type { Bounds } from "@/lib/types";

// A keyboard way to choose a place: its latitude and longitude, inside the
// map's grid (phase 5, open question 7; proposed by Claude and implemented at
// the user's request of 2027-01-01, awaiting review).
export function CoordinateForm({
  bounds,
  onPick,
}: {
  bounds: Bounds;
  onPick: (lat: number, lon: number) => void;
}) {
  const t = useTranslations("map.coordinates");
  const locale = useLocale();
  const id = useId();
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [wrong, setWrong] = useState(false);
  const deg = (v: number) => v.toLocaleString(locale, { maximumFractionDigits: 2 });
  // Accept a decimal comma as well as a point.
  const read = (v: string) => (v.trim() === "" ? NaN : Number(v.trim().replace(",", ".")));

  return (
    <form
      className="rounded-card border border-border p-3 text-sm"
      aria-labelledby={`${id}-heading`}
      onSubmit={(e) => {
        e.preventDefault();
        const a = read(lat);
        const b = read(lon);
        const inside =
          a >= bounds.south && a <= bounds.north && b >= bounds.west && b <= bounds.east;
        setWrong(!inside);
        if (inside) onPick(a, b);
      }}
    >
      <p id={`${id}-heading`} className="font-semibold">
        {t("heading")}
      </p>
      <div className="mt-2 flex gap-2">
        <label className="flex-1">
          <span className="block text-muted">{t("latitude")}</span>
          <input
            inputMode="decimal"
            autoComplete="off"
            value={lat}
            onChange={(e) => setLat(e.target.value)}
            aria-invalid={wrong}
            className="tabular mt-1 w-full rounded-md border border-border bg-surface px-2 py-1"
          />
        </label>
        <label className="flex-1">
          <span className="block text-muted">{t("longitude")}</span>
          <input
            inputMode="decimal"
            autoComplete="off"
            value={lon}
            onChange={(e) => setLon(e.target.value)}
            aria-invalid={wrong}
            className="tabular mt-1 w-full rounded-md border border-border bg-surface px-2 py-1"
          />
        </label>
      </div>
      <button
        type="submit"
        className="mt-2 rounded-md border border-accent px-3 py-1.5 hover:bg-accent hover:text-surface"
      >
        {t("show")}
      </button>
      {wrong && (
        <p role="alert" className="mt-2 text-muted">
          {t("outside", {
            south: deg(bounds.south),
            north: deg(bounds.north),
            west: deg(bounds.west),
            east: deg(bounds.east),
          })}
        </p>
      )}
    </form>
  );
}
