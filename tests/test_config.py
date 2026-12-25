"""Settings: environment variables and seasons.yaml."""

import pytest

from seasonal import config


def test_missing_variable_is_named(monkeypatch):
    monkeypatch.delenv(config.CHIRPS_DIR_VAR, raising=False)
    with pytest.raises(config.ConfigError, match=config.CHIRPS_DIR_VAR):
        config.data_folders(config.CHIRPS_DIR_VAR)


def test_folder_that_does_not_exist_is_named(monkeypatch, tmp_path):
    missing = tmp_path / "nowhere"
    monkeypatch.setenv(config.C3S_DIR_VAR, str(missing))
    with pytest.raises(config.ConfigError, match="nowhere"):
        config.data_folders(config.C3S_DIR_VAR)


def test_several_folders_separated_by_semicolon(monkeypatch, tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setenv(config.C3S_DIR_VAR, f"{a}; {b};")
    assert config.data_folders(config.C3S_DIR_VAR) == [a, b]


def test_data_dir_defaults_to_repo_data(monkeypatch):
    monkeypatch.delenv(config.DATA_DIR_VAR, raising=False)
    assert config.data_dir() == config.REPO_ROOT / "data"


def test_belg_entry_matches_methodology():
    belg = config.seasons()["belg"]
    assert belg.months == (2, 3, 4, 5)
    assert belg.sub_seasons == {"FM": (2, 3), "AM": (4, 5)}
    assert belg.start_months == (1, 2, 3, 4, 5)
    assert belg.record_start_year == 1981
    assert belg.hindcast_period == (1993, 2016)
    assert belg.tercile_reference_period == (1991, 2020)
    assert belg.c3s_variables == ("rainfall", "sst")


def test_sub_season_outside_season_is_rejected(tmp_path):
    (tmp_path / "seasons.yaml").write_text(
        "bad:\n  name: Bad\n  months: [2, 3]\n  sub_seasons: {X: [4]}\n  start_months: [1]\n"
        "  record_start_year: 1993\n  hindcast_period: [1993, 2016]\n"
        "  tercile_reference_period: [1991, 2020]\n  c3s_variables: [rainfall]\n",
        encoding="utf-8",
    )
    with pytest.raises(config.ConfigError, match="sub-season X"):
        config.seasons(tmp_path)


def test_regimes_and_cca_settings_match_methodology():
    r = config.domain("ethiopia").regimes
    assert r.adm == "ADM2" and r.min_area_fraction == 0.5
    assert set(r.units) == {"south_southeast", "northeast"}
    assert "Borena" in r.units["south_southeast"][1]
    assert len(r.units["south_southeast"][1]) == 10
    assert r.units["northeast"][1] == (
        "North Wollo",
        "South Wollo",
        "North Shewa(R3)",
        "Southern",
    )
    s = config.cca_settings()
    assert s.sst_box == {"south": -30.0, "north": 30.0, "west": 30.0, "east": -80.0}
    assert (s.sst_modes, s.rain_modes, s.cca_modes) == ((3, 8), (4, 6), (1, 3))


def test_cca_modes_cannot_exceed_the_field_modes(tmp_path):
    (tmp_path / "models.yaml").write_text(
        "cca:\n"
        "  sst_box: {south: -30, north: 30, west: 30, east: -80}\n"
        "  sst_modes: {min: 2, max: 8}\n"
        "  rain_modes: {min: 4, max: 6}\n"
        "  cca_modes: {min: 1, max: 3}\n"
    )
    with pytest.raises(config.ConfigError, match="cca_modes.max"):
        config.cca_settings(tmp_path)
