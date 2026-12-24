"""Download helpers, without any network access."""

import io
import json
import urllib.error
import urllib.request

import pytest

from seasonal.data import download
from seasonal.data.download import (
    Receipts,
    era5_file_name,
    era5_groups,
    era5_request,
    month_range,
)

AREA = {"north": 50, "west": -20, "south": -30, "east": 110}


def test_era5_groups_join_whole_years_and_keep_partial_years_alone():
    groups = era5_groups("1980-12", "2026-11")
    assert [(g[0][0], g[0][-1], len(g[0])) for g in groups] == [
        ("1980", "1980", 1),
        ("1981", "2025", 45),
        ("2026", "2026", 1),
    ]
    assert groups[0][1] == ["12"]
    assert groups[2][1] == [f"{m:02d}" for m in range(1, 12)]
    covered = sum(len(y) * len(m) for y, m in groups)
    assert covered == len(month_range("1980-12", "2026-11")) == 552


def test_era5_file_names_and_request():
    assert era5_file_name("pl", ["1980"]) == "era5_pl_1980.grib"
    assert era5_file_name("sl", ["1981", "2025"]) == "era5_sl_1981-2025.grib"
    dataset, request = era5_request("pl", ["1981", "1982"], ["01", "02"], AREA)
    assert dataset == "reanalysis-era5-pressure-levels-monthly-means"
    assert request["year"] == ["1981", "1982"]
    assert request["pressure_level"] == ["200", "850"]
    assert request["area"] == [50, -20, -30, 110]  # north, west, south, east
    _, sl = era5_request("sl", ["1981"], ["01"], AREA)
    assert "pressure_level" not in sl


def test_receipts_merge_with_what_is_on_disk(tmp_path):
    a, b = tmp_path / "a.bin", tmp_path / "b.bin"
    a.write_bytes(b"a")
    b.write_bytes(b"b")
    first, second = Receipts(tmp_path), Receipts(tmp_path)  # two writers
    first.add(a, {"bytes": 1, "sha256": download.sha256(a)})
    second.add(b, {"bytes": 1, "sha256": download.sha256(b)})
    on_disk = json.loads((tmp_path / "receipts.json").read_text())
    assert set(on_disk) == {"a.bin", "b.bin"}


def test_rate_limited_requests_wait_and_try_again(monkeypatch):
    calls, waits = [], []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) < 3:
            raise urllib.error.HTTPError(
                request.full_url,
                429,
                "Too Many Requests",
                {"Retry-After": "2"},
                io.BytesIO(),
            )
        return "response"

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(download.time, "sleep", waits.append)
    request = urllib.request.Request("https://example.invalid/file")
    assert download._open_politely(request) == "response"
    assert len(calls) == 3 and waits == [2, 2]


def test_other_http_errors_are_not_retried(monkeypatch):
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(
            request.full_url, 404, "Not Found", {}, io.BytesIO()
        )

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(urllib.error.HTTPError):
        download._open_politely(urllib.request.Request("https://example.invalid/x"))
