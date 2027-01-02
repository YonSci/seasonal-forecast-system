"use client";

// The forecast map: MapLibre reads the pre-rendered PMTiles straight from the
// published store (R2 from phase 8), never from the API. No basemap: the page
// background, the national border and the forecast layers (decision of 2026-12-25).

import {
  addProtocol,
  AttributionControl,
  type GeoJSONSource,
  Map as MapLibreMap,
  Marker,
  NavigationControl,
  setWorkerUrl,
  type StyleSpecification,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { Protocol } from "pmtiles";
import { useEffect, useRef } from "react";
import type { ForecastMeta, Layer } from "@/lib/types";

let protocolAdded = false;
function addPmtilesProtocol() {
  if (protocolAdded) return;
  // Copied into public/ by scripts/copy-maplibre-worker.mjs before each build.
  setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");
  addProtocol("pmtiles", new Protocol().tile);
  protocolAdded = true;
}

function token(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

/** Diagonal hatch over the cells with no reliable forecast: a second signal besides the grey. */
function hatch(colour: string): ImageData {
  const size = 16; // drawn at pixel ratio 2: an 8 px pattern
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  ctx.strokeStyle = colour;
  ctx.lineWidth = 2;
  ctx.globalAlpha = 0.7;
  for (const offset of [-size, 0, size]) {
    ctx.beginPath();
    ctx.moveTo(offset, size);
    ctx.lineTo(offset + size, 0);
    ctx.stroke();
  }
  return ctx.getImageData(0, 0, size, size);
}

/** The outlines under a layer's grey cells: a threshold preset has its own mask. */
function statusUrl(folderUrl: string, meta: MapMeta, layer: Layer | undefined): string {
  return `${folderUrl}/${layer?.status_geojson ?? meta.status_geojson}`;
}

/** What the map reads from a forecast's metadata: its grid and its grey cells. */
export type MapMeta = Pick<ForecastMeta, "grid" | "status_geojson">;

export type ForecastMapProps = {
  meta: MapMeta;
  layers: Record<string, Layer>; // the forecast's layers and the analogue years' maps
  order: string[]; // the keys of layers, in the order of the layer switch
  folderUrl: string; // the forecast's folder in the published store
  outlineUrl: string | null;
  layer: string;
  attribution: string;
  label: string; // the map's accessible name
  picked: { lat: number; lon: number } | null;
  onPick: (lat: number, lon: number) => void;
};

export default function ForecastMap({
  meta,
  layers: mapLayers,
  order,
  folderUrl,
  outlineUrl,
  layer,
  attribution,
  label,
  picked,
  onPick,
}: ForecastMapProps) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MapLibreMap | null>(null);
  const markerRef = useRef<Marker | null>(null);
  const pickRef = useRef(onPick);
  const layerRef = useRef(layer);
  const metaRef = useRef(meta);
  const labelRef = useRef(label);
  const layersRef = useRef({ mapLayers, order });

  useEffect(() => {
    pickRef.current = onPick;
    metaRef.current = meta;
    labelRef.current = label;
    layersRef.current = { mapLayers, order };
  }, [onPick, meta, label, mapLayers, order]);

  // Create the map once per forecast.
  useEffect(() => {
    if (!container.current) return;
    addPmtilesProtocol();
    const meta = metaRef.current;
    const { mapLayers, order } = layersRef.current;
    const b = meta.grid.bounds;
    container.current.setAttribute("data-map-state", "loading");
    const sources: StyleSpecification["sources"] = {};
    const layers: StyleSpecification["layers"] = [
      { id: "background", type: "background", paint: { "background-color": token("--color-bg") } },
    ];
    for (const key of order) {
      const l = mapLayers[key];
      if (!l) continue;
      sources[key] = {
        type: "raster",
        url: `pmtiles://${folderUrl}/${l.pmtiles}`,
        tileSize: 256,
        bounds: [b.west, b.south, b.east, b.north],
      };
      layers.push({
        id: key,
        type: "raster",
        source: key,
        layout: { visibility: key === layerRef.current ? "visible" : "none" },
        paint: { "raster-resampling": "nearest", "raster-fade-duration": 0 },
      });
    }
    const first = mapLayers[layerRef.current];
    sources.status = { type: "geojson", data: statusUrl(folderUrl, meta, first) };
    layers.push(
      {
        id: "no-forecast-hatch",
        type: "fill",
        source: "status",
        filter: ["==", ["get", "status"], "no_reliable_forecast"],
        layout: { visibility: first?.masked_by_skill === false ? "none" : "visible" },
        paint: { "fill-pattern": "hatch" },
      },
      {
        id: "outside-season",
        type: "line",
        source: "status",
        filter: ["==", ["get", "status"], "outside_season"],
        paint: { "line-color": token("--color-map-dry-outline"), "line-width": 1.5 },
      },
    );
    if (outlineUrl) {
      sources.outline = { type: "geojson", data: outlineUrl };
      layers.push({
        id: "border",
        type: "line",
        source: "outline",
        paint: { "line-color": token("--color-map-border"), "line-width": 1.2 },
      });
    }
    const map = new MapLibreMap({
      container: container.current,
      style: { version: 8, sources, layers },
      bounds: [b.west, b.south, b.east, b.north],
      fitBoundsOptions: { padding: 16 },
      maxBounds: [b.west - 8, b.south - 8, b.east + 8, b.north + 8],
      minZoom: 3,
      maxZoom: 10,
      attributionControl: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
    });
    map.touchZoomRotate.disableRotation();
    map.keyboard.disableRotation();
    map.addControl(new NavigationControl({ showCompass: false }), "top-right");
    map.addControl(new AttributionControl({ compact: false, customAttribution: attribution }));
    map.setMissingStyleImageResolver((id) => {
      if (id === "hatch" && !map.hasImage("hatch")) {
        map.addImage("hatch", hatch(token("--color-map-hatch")), { pixelRatio: 2 });
      }
    });
    map.on("click", (e) => pickRef.current(e.lngLat.lat, e.lngLat.lng));
    // Marks when everything visible has been drawn, for the screenshot tests.
    map.on("idle", () => {
      const v = map.getBounds();
      container.current?.setAttribute(
        "data-map-bounds",
        JSON.stringify([v.getWest(), v.getSouth(), v.getEast(), v.getNorth()]),
      );
      container.current?.setAttribute("data-map-state", "idle");
    });
    map.on("dataloading", () => container.current?.setAttribute("data-map-state", "loading"));
    map.getCanvas().setAttribute("aria-label", labelRef.current);
    mapRef.current = map;

    // The page around the map follows the theme; the layers keep their colours.
    const observer = new MutationObserver(() => {
      if (map.getLayer("background")) {
        map.setPaintProperty("background", "background-color", token("--color-bg"));
        if (map.getLayer("border")) {
          map.setPaintProperty("border", "line-color", token("--color-map-border"));
        }
      }
    });
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      observer.disconnect();
      map.remove();
      mapRef.current = null;
    };
    // Rebuilt only for another forecast, which has its own folder; the layer
    // and the label change in place.
  }, [folderUrl, outlineUrl, attribution]);

  // Show the chosen layer.
  useEffect(() => {
    layerRef.current = layer;
    const map = mapRef.current;
    if (!map) return;
    container.current?.setAttribute("data-map-state", "loading");
    const { mapLayers, order } = layersRef.current;
    const apply = () => {
      map.once("idle", () => container.current?.setAttribute("data-map-state", "idle"));
      for (const key of order) {
        if (map.getLayer(key)) {
          map.setLayoutProperty(key, "visibility", key === layer ? "visible" : "none");
        }
      }
      // a preset's grey cells are its own; an analogue year's map has none
      const l = mapLayers[layer];
      (map.getSource("status") as GeoJSONSource | undefined)?.setData(
        statusUrl(folderUrl, metaRef.current, l),
      );
      map.setLayoutProperty(
        "no-forecast-hatch",
        "visibility",
        l?.masked_by_skill === false ? "none" : "visible",
      );
    };
    if (map.isStyleLoaded()) apply();
    else map.once("load", apply);
  }, [layer, folderUrl]);

  useEffect(() => {
    mapRef.current?.getCanvas().setAttribute("aria-label", label);
  }, [label]);

  // The marker of the picked place.
  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    markerRef.current?.remove();
    markerRef.current = picked
      ? new Marker({ color: token("--color-accent") }).setLngLat([picked.lon, picked.lat]).addTo(map)
      : null;
  }, [picked]);

  return <div ref={container} className="h-full w-full" data-testid="forecast-map" />;
}
