"""Country area fraction and the dry-mask flags."""

import dataclasses
import json

import numpy as np
import pytest
import xarray as xr

from seasonal import config
from seasonal.data.download import sha256
from seasonal.data.mask import (
    area_fraction,
    dry_mask_components,
    forecast_area,
    regime_masks,
)

# 2 x 2 cells of 0.25 degrees: 3.0-3.5 N, 33.0-33.5 E.
DOMAIN = config.Domain(
    key="test",
    name="Test",
    south=3.0,
    north=3.5,
    west=33.0,
    east=33.5,
    resolution=0.25,
    min_valid_fraction=0.5,
    country_mask=config.CountryMask("geoBoundaries gbOpen ADM0", "TST", 0.5),
    dry_mask=config.DryMask(50, 25, True, (2001, 2006)),
)


def _square(w, s, e, n):
    return [[w, s], [e, s], [e, n], [w, n], [w, s]]


def test_area_fraction_of_simple_shapes():
    # Covers the whole south-west cell and the west half of the south-east cell.
    poly = {"type": "Polygon", "coordinates": [_square(33.0, 3.0, 33.375, 3.25)]}
    f = area_fraction([poly], DOMAIN)
    assert f.dims == ("lat", "lon")
    np.testing.assert_allclose(f.sel(lat=3.125, lon=33.125), 1.0)
    np.testing.assert_allclose(f.sel(lat=3.125, lon=33.375), 0.5)
    np.testing.assert_allclose(f.sel(lat=3.375).values, 0.0)


def test_a_hole_in_the_polygon_is_outside():
    outer = _square(33.0, 3.0, 33.5, 3.5)
    hole = _square(33.0, 3.25, 33.25, 3.5)[::-1]  # the north-west cell, a lake
    f = area_fraction([{"type": "Polygon", "coordinates": [outer, hole]}], DOMAIN)
    np.testing.assert_allclose(f.sel(lat=3.375, lon=33.125), 0.0)
    np.testing.assert_allclose(f.sel(lat=3.125, lon=33.125), 1.0)


def _totals(season, fm, am):
    years = np.arange(2001, 2007)
    shape = (len(years), 1, 2)

    def arr(v):
        return (
            ("year", "lat", "lon"),
            np.broadcast_to(np.asarray(v, "float32"), shape).copy(),
        )

    return xr.Dataset(
        {"season": arr(season), "FM": arr(fm), "AM": arr(am)},
        coords={"year": years, "lat": [3.125], "lon": [33.125, 33.375]},
    )


def test_mean_thresholds_are_flagged_per_target():
    fm = np.array([[[10, 40]]] * 6, dtype="float32")  # cell 0 mean 10 < 25, cell 1 40
    t = _totals(np.full((6, 1, 2), 60.0), fm, np.full((6, 1, 2), 30.0))
    flags = dry_mask_components(t, DOMAIN.dry_mask)
    assert flags["below_minimum_FM"].values.tolist() == [[True, False]]
    assert not flags["below_minimum_season"].any()
    assert not flags["below_minimum_AM"].any()
    assert flags["complete_record"].all()


def test_zero_lower_tercile_needs_a_third_of_the_years_dry():
    # Six seasons; linear quantile at 1/3 lies between the 2nd and 3rd smallest.
    fm = np.zeros((6, 1, 2), dtype="float32") + 100
    fm[:3, 0, 0] = 0  # three dry seasons: lower tercile 0
    fm[:2, 0, 1] = 0  # two dry seasons: lower tercile above 0
    t = _totals(np.full((6, 1, 2), 200.0), fm, np.full((6, 1, 2), 100.0))
    flags = dry_mask_components(t, DOMAIN.dry_mask)
    assert flags["zero_lower_tercile_FM"].values.tolist() == [[True, False]]
    np.testing.assert_allclose(
        flags["lower_tercile_FM"].values[0, 1], 200 / 3, rtol=1e-5
    )


def test_dry_mask_uses_only_its_period_and_needs_all_of_it():
    t = _totals(
        np.full((6, 1, 2), 60.0), np.full((6, 1, 2), 30.0), np.full((6, 1, 2), 30.0)
    )
    longer = xr.concat([t, t.assign_coords(year=t["year"] + 6) * 0], dim="year")
    flags = dry_mask_components(
        longer, DOMAIN.dry_mask
    )  # 2007-2012 are zero, outside the period
    assert not flags["below_minimum_season"].any()
    short = config.DryMask(50, 25, True, (2001, 2020))
    with pytest.raises(ValueError, match="2001 to 2020"):
        dry_mask_components(t, short)


def test_incomplete_record_is_flagged():
    t = _totals(
        np.full((6, 1, 2), 60.0), np.full((6, 1, 2), 30.0), np.full((6, 1, 2), 30.0)
    )
    t["AM"][2, 0, 1] = np.nan
    flags = dry_mask_components(t, DOMAIN.dry_mask)
    assert flags["complete_record"].values.tolist() == [[True, False]]


def test_each_target_has_its_own_mask():
    # Cell 0: FM too dry, whole season and AM fine. Cell 1: AM tercile zero.
    fm = np.full((6, 1, 2), 40.0, dtype="float32")
    fm[:, 0, 0] = 10.0
    am = np.full((6, 1, 2), 100.0, dtype="float32")
    am[:3, 0, 1] = 0.0
    t = _totals(np.full((6, 1, 2), 200.0), fm, am)
    flags = dry_mask_components(t, DOMAIN.dry_mask)
    assert flags["masked_season"].values.tolist() == [[False, False]]
    assert flags["masked_FM"].values.tolist() == [[True, False]]
    assert flags["masked_AM"].values.tolist() == [[False, True]]
    country = xr.Dataset({"inside_country": xr.ones_like(flags["masked_FM"])})
    assert forecast_area(country, flags, "season").values.tolist() == [[True, True]]
    assert forecast_area(country, flags, "FM").values.tolist() == [[False, True]]


def test_zero_tercile_rule_can_be_switched_off():
    am = np.full((6, 1, 2), 100.0, dtype="float32")
    am[:3, 0, 1] = 0.0
    t = _totals(np.full((6, 1, 2), 200.0), np.full((6, 1, 2), 40.0), am)
    rule = config.DryMask(50, 25, False, (2001, 2006))
    flags = dry_mask_components(t, rule)
    assert flags["zero_lower_tercile_AM"].values.tolist() == [[False, True]]
    assert not flags["masked_AM"].any()


def _regime_domain(units, min_fraction=0.5):
    regimes = config.Regimes("geoBoundaries gbOpen ADM2", "ADM2", min_fraction, units)
    return dataclasses.replace(DOMAIN, regimes=regimes)


def _boundary_folder(tmp_path, zones):
    """An ADM2 file of named squares, with the receipt the reader checks."""
    folder = tmp_path / "raw" / "boundaries"
    folder.mkdir(parents=True)
    features = [
        {
            "type": "Feature",
            "properties": {"shapeName": name},
            "geometry": {"type": "Polygon", "coordinates": [_square(*box)]},
        }
        for name, box in zones.items()
    ]
    path = folder / "geoBoundaries-TST-ADM2.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    receipt = {path.name: {"bytes": path.stat().st_size, "sha256": sha256(path)}}
    (folder / "receipts.json").write_text(json.dumps(receipt))
    return path


def test_regime_cells_need_half_their_area_in_the_zones(tmp_path):
    _boundary_folder(
        tmp_path,
        {
            "A": (33.0, 3.0, 33.25, 3.25),  # the south-west cell
            "B": (33.25, 3.0, 33.5, 3.125),  # half of the south-east cell
            "C": (33.0, 3.25, 33.1, 3.5),  # 0.4 of the north-west cell
        },
    )
    domain = _regime_domain(
        {"south": ("South", ("A", "B")), "north": ("North", ("C",))}
    )
    ds = regime_masks(domain, data_dir=tmp_path)
    np.testing.assert_allclose(ds["fraction_south"].sel(lat=3.125).values, [1.0, 0.5])
    assert ds["in_south"].sel(lat=3.125).values.tolist() == [True, True]
    np.testing.assert_allclose(ds["fraction_north"].sel(lat=3.375, lon=33.125), 0.4)
    assert not ds["in_north"].values.any()
    assert ds.attrs["use"] == "reporting skill only, not fitting"


def test_regime_zone_names_and_overlaps_are_checked(tmp_path):
    path = _boundary_folder(tmp_path, {"A": (33.0, 3.0, 33.5, 3.5)})
    with pytest.raises(ValueError, match=r"zones not in .*\['Z'\]"):
        regime_masks(_regime_domain({"r": ("R", ("A", "Z"))}), data_dir=tmp_path)
    with pytest.raises(ValueError, match="two regimes"):
        regime_masks(
            _regime_domain({"r": ("R", ("A",)), "s": ("S", ("A",))}), data_dir=tmp_path
        )
    path.write_text(path.read_text() + " ")  # changed after download
    with pytest.raises(ValueError, match="receipt"):
        regime_masks(_regime_domain({"r": ("R", ("A",))}), data_dir=tmp_path)
