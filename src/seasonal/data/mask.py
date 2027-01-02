"""Country mask and dry-cell mask components on a domain's analysis grid.

Run as ``python -m seasonal.data.mask --domain <key> --season <key>``.

Country mask: the geoBoundaries ADM0 polygon (``data/raw/boundaries/``) is
rasterised on a fine grid of ``FINE_RESOLUTION`` degrees, by fine-cell centre,
and the share of fine cells inside the border is the area fraction of each
analysis cell. A cell is inside when the fraction is at least
``country_mask.min_area_fraction``. Fine cells are counted as equal in area:
within one 0.25 degree cell the cosine of latitude changes by less than 0.2%.
Written to ``<SEASONAL_DATA_DIR>/zarr/country_mask_<domain>.zarr``.

Dry mask: computed once from the CHIRPS season totals of ``dry_mask.period``
and never refitted inside cross-validation. Each target has its own mask
(decision of 2026-12-22): ``masked_<target>`` is set where that target's mean
is below its minimum (``season_min_mm`` for the whole season,
``sub_season_min_mm`` for a sub-season) or, when ``mask_zero_lower_tercile``
is set, where that target's own lower tercile boundary is zero. The flags,
means and tercile boundaries behind each mask are stored with it.
Written to ``<SEASONAL_DATA_DIR>/zarr/dry_mask_<season>_<domain>.zarr``.

Regimes: for reporting skill only. A cell belongs to a regime when at least
``regimes.min_area_fraction`` of its area lies in the regime's zones of the
geoBoundaries file named in ``regimes`` (decision of 2026-12-24).
Written to ``<SEASONAL_DATA_DIR>/zarr/regimes_<domain>.zarr``.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import xarray as xr

from seasonal import config
from seasonal.data.chirps import open_chirps
from seasonal.data.download import raw_dir, sha256
from seasonal.data.grid import analysis_grid, block_factor
from seasonal.data.targets import WHOLE_SEASON, season_totals, target_months

FINE_RESOLUTION = 0.005  # 50 per side: half a cell is a whole number of fine cells
GEOBOUNDARIES = "geoBoundaries gbOpen ADM0"
TERCILE = 1.0 / 3.0


def boundary_file(domain: config.Domain, data_dir: Path | None = None) -> Path:
    if domain.country_mask.source != GEOBOUNDARIES:
        raise ValueError(
            f"Only '{GEOBOUNDARIES}' boundaries are read; domain '{domain.key}' asks for "
            f"'{domain.country_mask.source}'."
        )
    return geoboundaries_file(domain.country_mask.iso3, "ADM0", data_dir)


def boundary_paths(domain: config.Domain, data_dir: Path | None = None) -> list[Path]:
    """Where the national boundary file and its receipts are, unchecked: what a
    forecast run reads (the outline). The regime units are read only to build
    the regime store, which the state holds instead."""
    folder = raw_dir(data_dir) / "boundaries"
    name = f"geoBoundaries-{domain.country_mask.iso3}-ADM0.geojson"
    return [folder / name, folder / "receipts.json"]


def geoboundaries_file(iso3: str, adm: str, data_dir: Path | None = None) -> Path:
    """A downloaded geoBoundaries GeoJSON, checked against its receipt."""
    folder = raw_dir(data_dir) / "boundaries"
    path = folder / f"geoBoundaries-{iso3}-{adm}.geojson"
    receipts = json.loads((folder / "receipts.json").read_text())
    rec = receipts.get(path.name)
    if (
        rec is None
        or path.stat().st_size != rec["bytes"]
        or sha256(path) != rec["sha256"]
    ):
        raise ValueError(f"{path} is missing or does not match its download receipt")
    return path


def area_fraction(
    geometries: list[dict], domain: config.Domain, fine: float = FINE_RESOLUTION
) -> xr.DataArray:
    """Share of each analysis cell inside the geometries, from 0 to 1."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin

    k = block_factor(fine, domain)
    lat, lon = analysis_grid(domain)
    rows, cols = len(lat) * k, len(lon) * k
    inside = rasterize(
        [(g, 1) for g in geometries],
        out_shape=(rows, cols),
        transform=from_origin(domain.west, domain.north, fine, fine),
        fill=0,
        all_touched=False,
        dtype="uint8",
    )
    # Rows run north to south; flip to ascending latitude, then average k x k blocks.
    blocks = inside[::-1].reshape(len(lat), k, len(lon), k).mean(axis=(1, 3))
    return xr.DataArray(
        blocks.astype("float32"),
        coords={"lat": lat, "lon": lon},
        dims=("lat", "lon"),
        attrs={"long_name": "fraction of the cell inside the national border"},
    )


def country_mask(domain: config.Domain, data_dir: Path | None = None) -> xr.Dataset:
    path = boundary_file(domain, data_dir)
    features = json.loads(path.read_text())["features"]
    fraction = area_fraction([f["geometry"] for f in features], domain)
    inside = fraction >= domain.country_mask.min_area_fraction
    inside.attrs = {
        "long_name": "cell is inside the national border",
        "rule": f"area fraction >= {domain.country_mask.min_area_fraction}",
    }
    return xr.Dataset(
        {"country_fraction": fraction, "inside_country": inside},
        attrs={
            "domain": domain.key,
            "boundary": f"{GEOBOUNDARIES}, {domain.country_mask.iso3}",
            "boundary_file": path.name,
            "boundary_sha256": sha256(path),
            "licence": "ODbL 1.0; boundaries from geoBoundaries (www.geoboundaries.org)",
            "fine_resolution_deg": FINE_RESOLUTION,
        },
    )


def dry_mask_components(totals: xr.Dataset, rule: config.DryMask) -> xr.Dataset:
    """The flags behind the dry mask, from the season totals of ``rule.period``."""
    first, last = rule.period
    period = totals.sel(year=slice(first, last)).chunk({"year": -1})
    n_years = last - first + 1
    if period.sizes["year"] != n_years:
        raise ValueError(f"The totals do not hold all seasons {first} to {last}")
    out = xr.Dataset()
    complete = xr.ones_like(period[WHOLE_SEASON].isel(year=0), dtype=bool)
    for key in totals.data_vars:
        values = period[key]
        complete = complete & values.notnull().all("year")
        out[f"mean_{key}"] = values.mean("year")
        out[f"lower_tercile_{key}"] = values.quantile(
            TERCILE, dim="year", method="linear"
        )
        out[f"zero_lower_tercile_{key}"] = out[f"lower_tercile_{key}"] <= 0
        limit = rule.season_min_mm if key == WHOLE_SEASON else rule.sub_season_min_mm
        out[f"below_minimum_{key}"] = out[f"mean_{key}"] < limit
        masked = out[f"below_minimum_{key}"]
        if rule.mask_zero_lower_tercile:
            masked = masked | out[f"zero_lower_tercile_{key}"]
        out[f"masked_{key}"] = masked
    out = out.drop_vars("quantile", errors="ignore")
    out["complete_record"] = complete
    out.attrs = {
        "period": [first, last],
        "season_min_mm": rule.season_min_mm,
        "sub_season_min_mm": rule.sub_season_min_mm,
        "mask_zero_lower_tercile": int(rule.mask_zero_lower_tercile),
        "tercile_method": "numpy quantile 1/3, linear, over the period's seasons",
        "combination": "one mask per target, from that target's own flags",
    }
    return out


def forecast_area(country: xr.Dataset, flags: xr.Dataset, target: str) -> xr.DataArray:
    """Cells modelled for one target: inside the country and not masked as dry."""
    return country["inside_country"] & ~flags[f"masked_{target}"]


def regime_masks(domain: config.Domain, data_dir: Path | None = None) -> xr.Dataset:
    """For each regime: the area fraction in its zones and the cells belonging to it.

    A zone name missing from the boundary file stops the run, and so does a cell
    that would belong to two regimes.
    """
    r = domain.regimes
    if r is None:
        raise ValueError(f"domain '{domain.key}' has no regimes in domains.yaml")
    if r.source != f"geoBoundaries gbOpen {r.adm}":
        raise ValueError(
            f"Only geoBoundaries gbOpen regimes are read, not '{r.source}'"
        )
    path = geoboundaries_file(domain.country_mask.iso3, r.adm, data_dir)
    features = json.loads(path.read_text())["features"]
    by_name: dict[str, list[dict]] = {}
    for f in features:
        by_name.setdefault(f["properties"]["shapeName"], []).append(f["geometry"])
    out = xr.Dataset()
    for key, (name, zones) in r.units.items():
        missing = [z for z in zones if z not in by_name]
        if missing:
            raise ValueError(f"regime {key}: zones not in {path.name}: {missing}")
        fraction = area_fraction([g for z in zones for g in by_name[z]], domain)
        fraction.attrs = {"long_name": f"fraction of the cell in {name}"}
        member = fraction >= r.min_area_fraction
        member.attrs = {"long_name": name, "zones": list(zones)}
        out[f"fraction_{key}"] = fraction
        out[f"in_{key}"] = member
    members = [out[f"in_{k}"] for k in r.units]
    if (sum(m.astype(int) for m in members) > 1).any():
        raise ValueError("a cell belongs to two regimes")
    out.attrs = {
        "domain": domain.key,
        "boundary": f"{r.source}, {domain.country_mask.iso3}",
        "boundary_file": path.name,
        "boundary_sha256": sha256(path),
        "rule": f"area fraction in the regime's zones >= {r.min_area_fraction}",
        "licence": "ODbL 1.0; boundaries from geoBoundaries (www.geoboundaries.org)",
        "use": "reporting skill only, not fitting",
    }
    return out


def regime_store(domain: config.Domain, data_dir: Path | None = None) -> Path:
    return (data_dir or config.data_dir()) / "zarr" / f"regimes_{domain.key}.zarr"


def _write(ds: xr.Dataset, path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ds.to_zarr(path, mode="w", consolidated=False)


def country_store(domain: config.Domain, data_dir: Path | None = None) -> Path:
    return (data_dir or config.data_dir()) / "zarr" / f"country_mask_{domain.key}.zarr"


def dry_store(
    season: config.Season, domain: config.Domain, data_dir: Path | None = None
) -> Path:
    return (
        (data_dir or config.data_dir())
        / "zarr"
        / f"dry_mask_{season.key}_{domain.key}.zarr"
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--domain", required=True)
    parser.add_argument("--season", required=True)
    args = parser.parse_args(argv)
    config.load_env()
    domain, season = config.domain(args.domain), config.seasons()[args.season]

    country = country_mask(domain).compute()
    _write(country, country_store(domain))
    inside = country["inside_country"]
    print(f"country mask: {int(inside.sum())} of {inside.size} cells inside")

    totals = season_totals(open_chirps(domain), season, domain.dry_mask.period)
    flags = dry_mask_components(totals, domain.dry_mask).compute()
    _write(flags, dry_store(season, domain))
    for key in target_months(season):
        for flag in (
            f"below_minimum_{key}",
            f"zero_lower_tercile_{key}",
            f"masked_{key}",
        ):
            n = int((flags[flag] & inside).sum())
            print(f"{flag}: {n} cells inside the country")
        print(
            f"forecast area {key}: {int(forecast_area(country, flags, key).sum())} cells"
        )
    if domain.regimes is not None:
        regimes = regime_masks(domain).compute()
        _write(regimes, regime_store(domain))
        area = forecast_area(country, flags, WHOLE_SEASON)
        for key, (name, _) in domain.regimes.units.items():
            cells = regimes[f"in_{key}"]
            print(
                f"regime {key} ({name}): {int(cells.sum())} cells, "
                f"{int((cells & inside).sum())} inside the country, "
                f"{int((cells & area).sum())} in the {WHOLE_SEASON} forecast area"
            )
    n = int((~flags["complete_record"] & inside).sum())
    print(f"incomplete record: {n} cells inside the country")


if __name__ == "__main__":
    main()
