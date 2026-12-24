"""The analysis grid and the domain configuration."""

import numpy as np
import pytest

from seasonal import config
from seasonal.data.grid import analysis_grid, block_factor


def test_ethiopia_domain_and_grid():
    domain = config.domain("ethiopia")
    assert (domain.south, domain.north, domain.west, domain.east) == (
        3.0,
        15.0,
        33.0,
        48.0,
    )
    assert domain.resolution == 0.25
    assert domain.min_valid_fraction == 0.5
    assert domain.dry_mask == config.DryMask(50, 25, True, (1981, 2026))
    lat, lon = analysis_grid(domain)
    assert (lat.size, lon.size) == (48, 60)
    assert (lat[0], lat[-1], lon[0], lon[-1]) == (3.125, 14.875, 33.125, 47.875)
    np.testing.assert_allclose(np.diff(lat), 0.25)
    assert block_factor(0.05, domain) == 5


def test_source_grid_that_does_not_nest_is_refused():
    with pytest.raises(ValueError, match="does not nest"):
        block_factor(0.1, config.domain("ethiopia"))


def test_unknown_domain_lists_known_ones():
    with pytest.raises(config.ConfigError, match="Known: ethiopia"):
        config.domain("atlantis")


def test_bound_off_the_grid_is_refused(tmp_path):
    (tmp_path / "domains.yaml").write_text(
        "bad:\n  name: Bad\n  bounds: {south: 3.1, north: 15.0, west: 33.0, east: 48.0}\n"
        "  resolution: 0.25\n  min_valid_fraction: 0.5\n"
        "  country_mask: {source: test, iso3: TST, min_area_fraction: 0.5}\n"
        "  dry_mask: {season_min_mm: 50, sub_season_min_mm: 25, mask_zero_lower_tercile: true, period: [1981, 2026]}\n",
        encoding="utf-8",
    )
    with pytest.raises(config.ConfigError, match="bound south"):
        config.domains(tmp_path)
