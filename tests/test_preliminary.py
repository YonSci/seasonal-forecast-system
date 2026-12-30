"""Preliminary CHIRPS for the observed months of an issue (phase 6).

Methodology, Preliminary CHIRPS (decisions of 2026-12-30): a month of the
season year that has no final file yet is taken from the preliminary store;
a final month always wins; the training years read final CHIRPS only.
"""

import json

import numpy as np
import pytest
import xarray as xr
from test_chirps import DOMAIN, _expected, _raster, _write_tif
from test_issues import SEASON

from seasonal.data import chirps
from seasonal.data.sample import SAMPLE_PATH
from seasonal.data.targets import total
from seasonal.models import run_heldout as run
from seasonal.outputs import publish


def _sample() -> xr.Dataset:
    return xr.open_zarr(SAMPLE_PATH, consolidated=False)[["precip"]]


def _split(cut: str, prelim_from: str, factor: float = 1.5):
    """Final CHIRPS before cut, and a preliminary store from prelim_from on, scaled."""
    sample = _sample()
    final = sample.sel(time=sample["time"] < np.datetime64(cut))
    prelim = sample.sel(time=slice(prelim_from, "2004-12")) * factor
    return final, prelim


def test_with_every_month_final_the_total_is_as_before():
    sample = _sample()
    _, prelim = _split("2005-01", "2004-02")
    part = run.observed_part(sample, (2, 3, 4), 2004, prelim)
    assert part.preliminary_months == ()
    expected = total(sample["precip"], (2, 3, 4)).sel(year=2004)
    np.testing.assert_array_equal(part.total.values, expected.values)


def test_months_without_a_final_file_come_from_the_preliminary_store():
    sample = _sample()
    final, prelim = _split("2004-03", "2004-02")  # February is in both stores
    part = run.observed_part(final, (2, 3, 4), 2004, prelim)
    assert part.preliminary_months == (3, 4)  # the final February wins
    p = sample["precip"]
    expected = p.sel(time="2004-02-01") + 1.5 * (
        p.sel(time="2004-03-01") + p.sel(time="2004-04-01")
    )
    np.testing.assert_allclose(part.total.values, expected.values, rtol=1e-6)
    assert part.total.dims == ("lat", "lon")


def test_a_month_in_neither_store_names_the_commands():
    final, prelim = _split("2004-03", "2004-04")  # March is in neither
    with pytest.raises(ValueError, match=r"months \[3\] of 2004.*chirps_prelim"):
        run.observed_part(final, (2, 3, 4), 2004, prelim)
    with pytest.raises(ValueError, match="neither a final nor a preliminary"):
        run.observed_part(final, (2, 3), 2004, None)


def test_the_training_years_read_final_chirps_only():
    # the issue totals come from the final store alone: a season year whose
    # months are not all final is not a training year, preliminary or not
    final, _ = _split("2004-03", "2004-02")
    parts = run.issue_totals(final, SEASON, "season", 3)
    assert int(parts.forecast["year"].max()) == 2003
    assert int(parts.known["year"].max()) == 2003


def test_preliminary_store_is_cut_from_a_wider_file_and_rewritten_whole(tmp_path):
    folder = tmp_path / "prelim_global_monthly"
    for i, month in enumerate(["1993-03", "1993-05"], start=1):  # a gap is allowed
        _write_tif(folder, month, _raster(i))
    store = tmp_path / "prelim.zarr"
    assert chirps.ingest_preliminary(folder, DOMAIN, store) == 2
    ds = xr.open_zarr(store, consolidated=False)
    assert [str(t)[:7] for t in ds["time"].values] == ["1993-03", "1993-05"]
    mean, valid = _expected(_raster(1))
    np.testing.assert_allclose(ds["precip"].isel(time=0).values, mean, rtol=1e-6)
    np.testing.assert_array_equal(ds["valid_cells"].isel(time=0).values, valid)
    assert "preliminary" in ds.attrs["source"]
    names = [f["name"] for f in json.loads(ds.attrs["source_files"])]
    assert names == ["chirps-v3.0.1993.03.tif", "chirps-v3.0.1993.05.tif"]

    (folder / "chirps-v3.0.1993.03.tif").unlink()  # its final file came out
    assert chirps.ingest_preliminary(folder, DOMAIN, store) == 1
    ds = xr.open_zarr(store, consolidated=False)
    assert [str(t)[:7] for t in ds["time"].values] == ["1993-05"]


def test_empty_preliminary_folder_names_the_download(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(FileNotFoundError, match="chirps_prelim"):
        chirps.ingest_preliminary(tmp_path / "empty", DOMAIN, tmp_path / "p.zarr")


def test_the_published_record_names_the_preliminary_files_used():
    files = [
        {"name": "chirps-v3.0.2004.03.tif", "bytes": 1, "sha256": "a"},
        {"name": "chirps-v3.0.2004.04.tif", "bytes": 2, "sha256": "b"},
        {"name": "chirps-v3.0.2003.04.tif", "bytes": 3, "sha256": "c"},
    ]
    prelim = xr.Dataset(attrs={"source_files": json.dumps(files)})
    assert publish._preliminary_inputs(prelim, 2004, ()) == {}
    used = publish._preliminary_inputs(prelim, 2004, (4,))
    assert used == {"chirps_preliminary_files": [files[1]]}
    meta = {
        "status": "demonstration",
        "issue": "2004-05",
        "target": "FM",
        "kind": "observed",
        "tercile_reference_period": [1994, 2002],
        "preliminary_months": [4],
        "cells": {},
        "category_shares": {},
    }
    assert "months [4] preliminary" in publish.summary_lines(meta)[0]
