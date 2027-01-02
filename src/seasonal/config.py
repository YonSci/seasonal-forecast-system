"""Settings from the environment (.env) and the YAML files in config/.

Nothing here guesses a path: a required variable that is missing, or a folder
that does not exist, raises ConfigError naming it.
"""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"

CHIRPS_DIR_VAR = "SEASONAL_CHIRPS_DIR"
C3S_DIR_VAR = "SEASONAL_C3S_DIR"
DATA_DIR_VAR = "SEASONAL_DATA_DIR"


class ConfigError(RuntimeError):
    """A setting is missing or invalid."""


def load_env(env_file: Path | None = None) -> None:
    """Load variables from .env into the environment; existing values win.

    Empty values are skipped, so that an empty CDSAPI_URL in .env does not hide
    the credentials in ~/.cdsapirc.
    """
    for key, value in dotenv_values(env_file or REPO_ROOT / ".env").items():
        if value and key not in os.environ:
            os.environ[key] = value


def data_folders(variable: str) -> list[Path]:
    """Folders named by a data-folder variable; several are separated by ';'."""
    value = os.environ.get(variable, "").strip()
    if not value:
        raise ConfigError(f"{variable} is not set. Add it to .env (see .env.example).")
    folders = [Path(part.strip()) for part in value.split(";") if part.strip()]
    for folder in folders:
        if not folder.is_dir():
            raise ConfigError(
                f"{variable} names a folder that does not exist: {folder}"
            )
    return folders


def data_dir() -> Path:
    """This project's folder for Zarr stores and outputs; defaults to data/."""
    value = os.environ.get(DATA_DIR_VAR, "").strip()
    return Path(value) if value else REPO_ROOT / "data"


@dataclass(frozen=True)
class Season:
    key: str
    name: str
    months: tuple[int, ...]
    sub_seasons: dict[str, tuple[int, ...]]
    start_months: tuple[int, ...]
    record_start_year: int
    hindcast_period: tuple[int, int]
    tercile_reference_period: tuple[int, int]
    c3s_variables: tuple[str, ...]


def _read_yaml(name: str, config_dir: Path | None) -> dict:
    path = (config_dir or CONFIG_DIR) / name
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path}")
    with path.open(encoding="utf-8") as f:
        content = yaml.safe_load(f)
    if not isinstance(content, dict) or not content:
        raise ConfigError(f"{path} is empty or not a mapping.")
    return content


def _season(key: str, entry: dict) -> Season:
    try:
        season = Season(
            key=key,
            name=str(entry["name"]),
            months=tuple(int(m) for m in entry["months"]),
            sub_seasons={
                k: tuple(int(m) for m in v) for k, v in entry["sub_seasons"].items()
            },
            start_months=tuple(int(m) for m in entry["start_months"]),
            record_start_year=int(entry["record_start_year"]),
            hindcast_period=(
                int(entry["hindcast_period"][0]),
                int(entry["hindcast_period"][1]),
            ),
            tercile_reference_period=(
                int(entry["tercile_reference_period"][0]),
                int(entry["tercile_reference_period"][1]),
            ),
            c3s_variables=tuple(str(v) for v in entry["c3s_variables"]),
        )
    except (KeyError, TypeError, ValueError, IndexError) as e:
        raise ConfigError(
            f"Season '{key}' in seasons.yaml is incomplete or invalid: {e!r}"
        ) from e
    months = (*season.months, *season.start_months)
    if not all(1 <= m <= 12 for m in months):
        raise ConfigError(f"Season '{key}': months must be between 1 and 12.")
    for sub, sub_months in season.sub_seasons.items():
        if not set(sub_months) <= set(season.months):
            raise ConfigError(
                f"Season '{key}': sub-season {sub} has months outside the season."
            )
    if season.hindcast_period[0] > season.hindcast_period[1]:
        raise ConfigError(f"Season '{key}': hindcast_period starts after it ends.")
    return season


def seasons(config_dir: Path | None = None) -> dict[str, Season]:
    """All seasons in seasons.yaml, keyed as in the file."""
    return {
        key: _season(key, entry)
        for key, entry in _read_yaml("seasons.yaml", config_dir).items()
    }


@dataclass(frozen=True)
class DryMask:
    season_min_mm: float
    sub_season_min_mm: float
    mask_zero_lower_tercile: bool
    period: tuple[int, int]  # seasons the mask is computed from, once, both inclusive


@dataclass(frozen=True)
class CountryMask:
    source: str
    iso3: str
    min_area_fraction: float


@dataclass(frozen=True)
class Regimes:
    """Rainfall regimes for reporting skill: named sets of boundary units."""

    source: str
    adm: str
    min_area_fraction: float
    units: dict[str, tuple[str, tuple[str, ...]]]  # key: (display name, zone names)


@dataclass(frozen=True)
class Domain:
    key: str
    name: str
    south: float
    north: float
    west: float
    east: float
    resolution: float
    min_valid_fraction: float
    country_mask: CountryMask
    dry_mask: DryMask
    regimes: Regimes | None = None


def _regimes(r: dict) -> Regimes:
    units = {
        key: (str(u["name"]), tuple(str(z) for z in u["zones"]))
        for key, u in r["units"].items()
    }
    if not units or any(not zones for _, zones in units.values()):
        raise ValueError("every regime needs at least one zone")
    return Regimes(
        source=str(r["source"]),
        adm=str(r["adm"]),
        min_area_fraction=float(r["min_area_fraction"]),
        units=units,
    )


def _on_lines(value: float, step: float) -> bool:
    return abs(value / step - round(value / step)) < 1e-6


def _domain(key: str, entry: dict) -> Domain:
    try:
        b, m, c = entry["bounds"], entry["dry_mask"], entry["country_mask"]
        domain = Domain(
            key=key,
            name=str(entry["name"]),
            south=float(b["south"]),
            north=float(b["north"]),
            west=float(b["west"]),
            east=float(b["east"]),
            resolution=float(entry["resolution"]),
            min_valid_fraction=float(entry["min_valid_fraction"]),
            country_mask=CountryMask(
                source=str(c["source"]),
                iso3=str(c["iso3"]),
                min_area_fraction=float(c["min_area_fraction"]),
            ),
            dry_mask=DryMask(
                season_min_mm=float(m["season_min_mm"]),
                sub_season_min_mm=float(m["sub_season_min_mm"]),
                mask_zero_lower_tercile=bool(m["mask_zero_lower_tercile"]),
                period=(int(m["period"][0]), int(m["period"][1])),
            ),
            regimes=_regimes(entry["regimes"]) if "regimes" in entry else None,
        )
    except (KeyError, TypeError, ValueError, IndexError) as e:
        raise ConfigError(
            f"Domain '{key}' in domains.yaml is incomplete or invalid: {e!r}"
        ) from e
    if not (domain.south < domain.north and domain.west < domain.east):
        raise ConfigError(
            f"Domain '{key}': bounds are not ordered south < north, west < east."
        )
    if domain.resolution <= 0:
        raise ConfigError(f"Domain '{key}': resolution must be positive.")
    for name in ("south", "north", "west", "east"):
        if not _on_lines(getattr(domain, name), domain.resolution):
            raise ConfigError(
                f"Domain '{key}': bound {name} is not on a {domain.resolution} degree grid line."
            )
    if not 0 < domain.min_valid_fraction <= 1:
        raise ConfigError(f"Domain '{key}': min_valid_fraction must be in (0, 1].")
    return domain


def domains(config_dir: Path | None = None) -> dict[str, Domain]:
    """All domains in domains.yaml, keyed as in the file."""
    return {
        key: _domain(key, entry)
        for key, entry in _read_yaml("domains.yaml", config_dir).items()
    }


def domain(key: str, config_dir: Path | None = None) -> Domain:
    """One domain by key; an unknown key raises ConfigError listing the known ones."""
    known = domains(config_dir)
    if key not in known:
        raise ConfigError(f"Unknown domain '{key}'. Known: {', '.join(sorted(known))}.")
    return known[key]


def predictor_settings(config_dir: Path | None = None) -> dict:
    """The contents of predictors.yaml: fields, predictor definitions and pools."""
    content = _read_yaml("predictors.yaml", config_dir)
    for key in ("fields", "predictors", "pools"):
        if key not in content:
            raise ConfigError(f"predictors.yaml has no '{key}' section.")
    for key, entry in content["fields"].items():
        if "dataset" in entry and not entry.get("source"):
            raise ConfigError(f"Field '{key}' has no 'source' code.")
    for key, entry in content["predictors"].items():
        status = entry.get("status")
        if status not in ("published", "project definition"):
            raise ConfigError(
                f"Predictor '{key}': status must be 'published' or 'project definition'."
            )
        if status == "published" and not entry.get("reference"):
            raise ConfigError(
                f"Predictor '{key}' is marked published but has no reference."
            )
        if entry.get("detrend") not in (None, "linear"):
            raise ConfigError(
                f"Predictor '{key}': detrend must be 'linear' or left out."
            )
    for season, countries in content["pools"].items():
        for country, pool in countries.items():
            unknown = set(pool["predictors"]) - set(content["predictors"])
            if unknown:
                raise ConfigError(
                    f"Pool {season}/{country} names unknown predictors: {sorted(unknown)}"
                )
            fsst = pool.get("forecast_sst")
            if fsst is None:
                continue
            names = fsst.get("predictors") or []
            if not fsst.get("system") or not names:
                raise ConfigError(
                    f"Pool {season}/{country} forecast_sst needs a system and predictors."
                )
            not_sst = [
                n
                for n in names
                if content["predictors"].get(n, {}).get("field") != "ersst"
            ]
            if not_sst:
                raise ConfigError(
                    f"Pool {season}/{country} forecast_sst: not SST predictors: {not_sst}"
                )
    return content


def predictor_pool(season: str, domain: str, config_dir: Path | None = None) -> dict:
    """The predictor pool of one season and country: lag_months and predictor keys."""
    pools = predictor_settings(config_dir)["pools"]
    try:
        return pools[season][domain]
    except KeyError as e:
        raise ConfigError(
            f"No predictor pool for season '{season}' and country '{domain}'."
        ) from e


@dataclass(frozen=True)
class EofSettings:
    min_components: int
    max_components: int
    n_alphas: int
    alpha_ratio: float
    max_iter: int


def eof_settings(config_dir: Path | None = None) -> EofSettings:
    """The eof_baseline section of models.yaml."""
    content = _read_yaml("models.yaml", config_dir)
    try:
        m = content["eof_baseline"]
        s = EofSettings(
            min_components=int(m["components"]["min"]),
            max_components=int(m["components"]["max"]),
            n_alphas=int(m["lasso"]["n_alphas"]),
            alpha_ratio=float(m["lasso"]["alpha_ratio"]),
            max_iter=int(m["lasso"]["max_iter"]),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError(
            f"models.yaml eof_baseline is incomplete or invalid: {e!r}"
        ) from e
    if not 1 <= s.min_components <= s.max_components:
        raise ConfigError("models.yaml eof_baseline: need 1 <= components.min <= max.")
    if s.n_alphas < 2 or not 0 < s.alpha_ratio < 1:
        raise ConfigError(
            "models.yaml eof_baseline: need n_alphas >= 2, 0 < alpha_ratio < 1."
        )
    return s


@dataclass(frozen=True)
class CcaSettings:
    sst_box: dict[str, float]
    sst_modes: tuple[int, int]
    rain_modes: tuple[int, int]
    cca_modes: tuple[int, int]


def cca_settings(config_dir: Path | None = None) -> CcaSettings:
    """The cca section of models.yaml."""
    content = _read_yaml("models.yaml", config_dir)
    try:
        m = content["cca"]
        s = CcaSettings(
            sst_box={
                k: float(m["sst_box"][k]) for k in ("south", "north", "west", "east")
            },
            sst_modes=(int(m["sst_modes"]["min"]), int(m["sst_modes"]["max"])),
            rain_modes=(int(m["rain_modes"]["min"]), int(m["rain_modes"]["max"])),
            cca_modes=(int(m["cca_modes"]["min"]), int(m["cca_modes"]["max"])),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError(f"models.yaml cca is incomplete or invalid: {e!r}") from e
    for name in ("sst_modes", "rain_modes", "cca_modes"):
        lo, hi = getattr(s, name)
        if not 1 <= lo <= hi:
            raise ConfigError(f"models.yaml cca: need 1 <= {name}.min <= max.")
    if s.cca_modes[1] > min(s.sst_modes[0], s.rain_modes[0]):
        raise ConfigError(
            "models.yaml cca: cca_modes.max exceeds the fewest SST or rainfall modes."
        )
    return s


@dataclass(frozen=True)
class C3sSystem:
    key: str  # this project's name for it, e.g. eccc_4
    centre: str  # Climate Data Store originating_centre
    systems: dict[int, str]  # start month -> system version


@dataclass(frozen=True)
class C3sSettings:
    dataset: str
    rainfall_margin: float
    sst_area: dict[str, float]
    sst_systems: tuple[str, ...]
    systems: dict[str, C3sSystem]
    pool_half_width: int
    realtime_draws: int  # random member subsets of a real-time ensemble
    realtime_seed: int


def c3s_settings(config_dir: Path | None = None) -> C3sSettings:
    """The c3s section of models.yaml."""
    content = _read_yaml("models.yaml", config_dir)
    try:
        m = content["c3s"]
        centres = m.get("centres") or {}
        systems = {
            str(key): C3sSystem(
                key=str(key),
                centre=str(centres.get(key, key)),
                systems={int(month): str(v) for month, v in by_month.items()},
            )
            for key, by_month in m["systems"].items()
        }
        s = C3sSettings(
            dataset=str(m["dataset"]),
            rainfall_margin=float(m["rainfall_margin"]),
            sst_area={
                k: float(m["sst_area"][k]) for k in ("south", "north", "west", "east")
            },
            sst_systems=tuple(str(v) for v in m["sst_systems"]),
            systems=systems,
            pool_half_width=int(m["pool_half_width"]),
            realtime_draws=int(m["realtime_members"]["draws"]),
            realtime_seed=int(m["realtime_members"]["seed"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ConfigError(f"models.yaml c3s is incomplete or invalid: {e!r}") from e
    if s.pool_half_width < 0:
        raise ConfigError("models.yaml c3s.pool_half_width must be 0 or more.")
    if s.realtime_draws < 1:
        raise ConfigError("models.yaml c3s.realtime_members.draws must be 1 or more.")
    unknown = set(s.sst_systems) - set(s.systems)
    if unknown:
        raise ConfigError(
            f"models.yaml c3s.sst_systems not in c3s.systems: {sorted(unknown)}"
        )
    for sys_ in s.systems.values():
        if not sys_.systems or not all(1 <= mo <= 12 for mo in sys_.systems):
            raise ConfigError(
                f"models.yaml c3s.systems.{sys_.key}: start months must be 1 to 12."
            )
    return s


@dataclass(frozen=True)
class MultiSystemSettings:
    method: str  # calibration whose skill screens the systems and whose probabilities are averaged
    keep_rpss_above: float


@dataclass(frozen=True)
class HybridSettings:
    statistical: tuple[str, ...]
    equal_within: float


def multi_system_settings(config_dir: Path | None = None) -> MultiSystemSettings:
    """The multi_system section of models.yaml."""
    m = _read_yaml("models.yaml", config_dir).get("multi_system")
    try:
        s = MultiSystemSettings(str(m["method"]), float(m["keep_rpss_above"]))
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError(
            f"models.yaml multi_system is incomplete or invalid: {e!r}"
        ) from e
    if s.method not in ("regression", "elr"):
        raise ConfigError("models.yaml multi_system.method must be regression or elr.")
    return s


def hybrid_settings(config_dir: Path | None = None) -> HybridSettings:
    """The hybrid section of models.yaml."""
    m = _read_yaml("models.yaml", config_dir).get("hybrid")
    try:
        s = HybridSettings(
            tuple(str(v) for v in m["statistical"]), float(m["equal_within"])
        )
    except (KeyError, TypeError, ValueError) as e:
        raise ConfigError(f"models.yaml hybrid is incomplete or invalid: {e!r}") from e
    if not set(s.statistical) <= {"eof_baseline", "cca"} or s.equal_within < 0:
        raise ConfigError(
            "models.yaml hybrid: statistical from eof_baseline, cca; equal_within >= 0."
        )
    return s


# Models the site can publish: the EOF baseline, and the multi-system mean of
# the calibrated C3S systems (proposed 2027-01-01; awaiting review).
PUBLISHED_MODELS = ("eof_baseline", "c3s_multi_regression")


def published_model(config_dir: Path | None = None) -> str:
    """models.yaml published.model: the model of every published forecast."""
    m = _read_yaml("models.yaml", config_dir).get("published") or {}
    model = m.get("model")
    if model not in PUBLISHED_MODELS:
        raise ConfigError(
            f"models.yaml published.model must be one of {PUBLISHED_MODELS}, not {model!r}."
        )
    return str(model)


def issued_enabled(config_dir: Path | None = None) -> bool:
    """models.yaml published.issued_enabled: whether a forecast may be published
    with the status 'issued' (decision of 2027-01-02: not yet)."""
    m = _read_yaml("models.yaml", config_dir).get("published") or {}
    value = m.get("issued_enabled", False)
    if not isinstance(value, bool):
        raise ConfigError("models.yaml published.issued_enabled must be true or false.")
    return value


def wait_until_day(config_dir: Path | None = None) -> int:
    """models.yaml published.wait_for_systems_until_day: before this day of the
    month the scheduled run waits for every configured C3S system of an issue;
    on it, or later, it publishes with the systems present (proposed by Claude
    and implemented at the user's request of 2027-01-02; awaiting review)."""
    m = _read_yaml("models.yaml", config_dir).get("published") or {}
    value = m.get("wait_for_systems_until_day")
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 28:
        raise ConfigError(
            "models.yaml published.wait_for_systems_until_day must be a day from 1 to 28."
        )
    return value


THRESHOLD_EVENTS = ("below", "above")


@dataclass(frozen=True)
class ThresholdPreset:
    key: str
    percentile: float  # of CHIRPS at each cell over the reference period
    event: str  # below or above the threshold


@dataclass(frozen=True)
class ThresholdSettings:
    rarest_percentile: float
    presets: tuple[ThresholdPreset, ...]
    triggers: dict
    mask_bss_above: float
    reliability_bins: int

    def preset(self, key: str) -> ThresholdPreset:
        for p in self.presets:
            if p.key == key:
                return p
        raise KeyError(key)


def threshold_settings(config_dir: Path | None = None) -> ThresholdSettings:
    """models.yaml thresholds: the presets, the rarest threshold offered, and
    partners' triggers, none built in (decisions of 2027-01-02)."""
    m = _read_yaml("models.yaml", config_dir).get("thresholds")
    try:
        s = ThresholdSettings(
            rarest_percentile=float(m["rarest_percentile"]),
            presets=tuple(
                ThresholdPreset(str(k), float(v["percentile"]), str(v["event"]))
                for k, v in m["presets"].items()
            ),
            triggers=dict(m.get("triggers") or {}),
            mask_bss_above=float(m["mask_bss_above"]),
            reliability_bins=int(m["reliability_bins"]),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ConfigError(
            f"models.yaml thresholds is incomplete or invalid: {e!r}"
        ) from e
    lo, hi = s.rarest_percentile, 100.0 - s.rarest_percentile
    for p in s.presets:
        if p.event not in THRESHOLD_EVENTS:
            raise ConfigError(f"threshold preset {p.key}: event must be below or above")
        if not lo <= p.percentile <= hi:
            raise ConfigError(
                f"threshold preset {p.key}: percentile {p.percentile:g} is rarer than "
                f"the rarest offered ({lo:g} to {hi:g})"
            )
    if s.reliability_bins < 2:
        raise ConfigError("models.yaml thresholds: reliability_bins must be 2 or more")
    return s


SKILL_SCORES = ("rpss", "rmsess", "acc")
SKILL_PERIODS = ("all", "hindcast_period")


LAYER_MASKS = ("terciles", "own")


@dataclass(frozen=True)
class MapLayer:
    key: str
    variable: str
    units: str
    breaks: tuple[
        float, ...
    ]  # class edges, increasing; a value on an edge is in the upper class
    colours: tuple[str, ...]  # one more than breaks, "#rrggbb"
    masked_by_skill: bool
    # "terciles": the forecast's skill mask; "own": the layer's values are
    # withheld by a mask of their own (the threshold presets)
    mask: str = "terciles"


@dataclass(frozen=True)
class MapSettings:
    skill_score: str
    skill_period: str
    skill_greater_than: float
    max_zoom: int
    no_reliable_forecast: str
    layers: dict[str, MapLayer]
    # below, near, above: the observed category maps of the scorecard
    category_colours: tuple[str, ...] = ()


def _hex(value: str) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 7
        and value[0] == "#"
        and all(c in "0123456789abcdefABCDEF" for c in value[1:])
    )


def map_settings(config_dir: Path | None = None) -> MapSettings:
    """maps.yaml: the skill mask, the tiles and the colours of the published layers."""
    content = _read_yaml("maps.yaml", config_dir)
    try:
        sm, tiles, colours = content["skill_mask"], content["tiles"], content["colours"]
        layers = {
            key: MapLayer(
                key=key,
                variable=str(e["variable"]),
                units=str(e["units"]),
                breaks=tuple(float(b) for b in e["breaks"]),
                colours=tuple(str(c) for c in e["colours"]),
                masked_by_skill=bool(e["masked_by_skill"]),
                mask=str(e.get("mask", "terciles")),
            )
            for key, e in content["layers"].items()
        }
        s = MapSettings(
            skill_score=str(sm["score"]),
            skill_period=str(sm["period"]),
            skill_greater_than=float(sm["greater_than"]),
            max_zoom=int(tiles["max_zoom"]),
            no_reliable_forecast=str(colours["no_reliable_forecast"]),
            layers=layers,
            category_colours=tuple(str(c) for c in colours.get("categories", ())),
        )
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ConfigError(f"maps.yaml is incomplete or invalid: {e!r}") from e
    if s.skill_score not in SKILL_SCORES:
        raise ConfigError(f"maps.yaml skill_mask.score must be one of {SKILL_SCORES}.")
    if s.skill_period not in SKILL_PERIODS:
        raise ConfigError(
            f"maps.yaml skill_mask.period must be one of {SKILL_PERIODS}."
        )
    if not 1 <= s.max_zoom <= 14:
        raise ConfigError("maps.yaml tiles.max_zoom must be between 1 and 14.")
    if not _hex(s.no_reliable_forecast):
        raise ConfigError("maps.yaml colours.no_reliable_forecast must be #rrggbb.")
    if s.category_colours and (
        len(s.category_colours) != 3 or not all(map(_hex, s.category_colours))
    ):
        raise ConfigError("maps.yaml colours.categories must be three #rrggbb colours.")
    for layer in s.layers.values():
        if layer.mask not in LAYER_MASKS:
            raise ConfigError(
                f"maps.yaml layer {layer.key}: mask must be one of {LAYER_MASKS}."
            )
        b = layer.breaks
        if not b or any(x >= y for x, y in itertools.pairwise(b)):
            raise ConfigError(f"maps.yaml layer {layer.key}: breaks must increase.")
        if len(layer.colours) != len(b) + 1 or not all(map(_hex, layer.colours)):
            raise ConfigError(
                f"maps.yaml layer {layer.key}: need len(breaks) + 1 colours as #rrggbb."
            )
    return s
