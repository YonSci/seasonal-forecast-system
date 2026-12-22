"""Settings from the environment (.env) and the YAML files in config/.

Nothing here guesses a path: a required variable that is missing, or a folder
that does not exist, raises ConfigError naming it.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "config"

CHIRPS_DIR_VAR = "SEASONAL_CHIRPS_DIR"
C3S_DIR_VAR = "SEASONAL_C3S_DIR"
DATA_DIR_VAR = "SEASONAL_DATA_DIR"


class ConfigError(RuntimeError):
    """A setting is missing or invalid."""


def load_env(env_file: Path | None = None) -> None:
    """Load variables from .env into the environment; existing values win."""
    load_dotenv(env_file or REPO_ROOT / ".env", override=False)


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
