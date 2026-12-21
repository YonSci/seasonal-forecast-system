# Phase 0: repository layout, environment and CI

Date: 2026-12-22

## 1. What was built

| File or folder | What it does |
| --- | --- |
| `pyproject.toml` | Package `seasonal` under `src/`, `requires-python = ">=3.12"`, hatchling build backend. Core dependencies and the `dev` group (pytest, ruff) were written by `uv add`, so the lower bounds are uv's resolved versions, not pins typed by hand. Ruff targets py312 and skips `notebooks/` and `frontend/`; pytest looks in `tests/`. |
| `uv.lock` | Lockfile for 90 resolved packages (2,691 lines). Committed. |
| `.venv/` | uv virtual environment on CPython 3.12.16, which uv downloaded (21.4 MiB) because no 3.12 was installed. Git-ignored. |
| `src/seasonal/__init__.py` | The package, with `__version__ = "0.1.0"` only. |
| `src/seasonal/{data,predictors,models,validation,outputs,pipeline}/` | Empty subpackage folders, each holding only `.gitkeep`. No `__init__.py` or placeholder modules; each phase adds those. |
| `config/`, `api/`, `frontend/`, `notebooks/`, `tests/data/`, `docs/progress/` | Empty folders, each holding `.gitkeep`. |
| `data/` | Local folder for Zarr stores and outputs. Git-ignored. |
| `tests/test_package.py` | Smoke test that checks `import seasonal` works. Without it, pytest exits with code 5 ("no tests ran") and CI fails. |
| `.env.example` | The nine variable names from CLAUDE.md, with empty values. |
| `.gitignore` | The required entries, plus `.pytest_cache/`, `.ruff_cache/`, `*.egg-info/`, `.ipynb_checkpoints/` and `.next/`. Has the exception `!tests/data/**` for the sample files. |
| `.github/workflows/tests.yml` | Runs on every push and pull request, on ubuntu-latest: `astral-sh/setup-uv@v6`, `uv python install 3.12`, `uv sync --locked`, `uv run ruff check .`, `uv run pytest`. |
| `README.md` | Short description and quick start. |
| `.git/` | Git repository on branch `main`, pushed to the public GitHub repository https://github.com/YonSci/seasonal-forecast-system (remote `origin`). First commit `33b0414` holds all phase 0 files (23 files); `c737a34` and the commit carrying this update change only this report. |

## 2. Test results

uv was installed with `pip install uv` (uv 0.14.0). It landed in the user site-packages of Python 3.13, which is not on PATH, so every uv command was run as `python -m uv ...`.

```
$ python -m uv venv --python 3.12
Downloading cpython-3.12.16-windows-x86_64-none (download) (21.4MiB)
Using CPython 3.12.16
Creating virtual environment at: .venv

$ python -m uv add ... (the five groups from CLAUDE.md), python -m uv add --dev pytest ruff, python -m uv sync
Resolved 90 packages in 6ms
Checked 89 packages in 15ms
```

```
$ uv run pytest
============================= test session starts =============================
platform win32 -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0
rootdir: D:\seasonal_forecast_system
configfile: pyproject.toml
testpaths: tests
plugins: zarr-3.4.2
collected 1 item

tests\test_package.py .                                                  [100%]

============================== 1 passed in 0.08s ==============================
exit=0
```

```
$ uv run ruff check .
All checks passed!
exit=0
```

```
$ uv lock --check
Resolved 90 packages in 3ms
exit=0
```

CI on GitHub Actions, first run on the push of `c737a34` to `main` (run 50915997362, https://github.com/YonSci/seasonal-forecast-system/actions/runs/50915997362). Result: success, job `test` finished in 18 s. Lines from the job log:

```
Installed Python 3.12.16 in 608ms
Resolved 90 packages in 1ms
Installed 87 packages in 1.28s
All checks passed!
platform linux -- Python 3.12.16, pytest-9.2.0, pluggy-1.7.0
collected 1 item
============================== 1 passed in 0.01s ===============================
```

`uv sync --locked` accepted the lockfile made on Windows, so `uv.lock` also resolves on Linux. The run raised one annotation: `actions/checkout@v4` and `astral-sh/setup-uv@v6` target Node.js 20, which GitHub is retiring, and were run on Node.js 24 instead. The run still passed.

## 3. Evidence

ecCodes, needed by cfgrib:

```
$ uv run python -m cfgrib selfcheck
Found: ecCodes v2.51.0.
Your system is ready.
```

The `eccodes` PyPI wheel provides a working ecCodes on this Windows machine, so the conda-forge fallback (`environment.yml`) is not needed.

Every declared package imports in the venv: xarray, dask, zarr, netCDF4, h5netcdf, numpy, pandas, bottleneck, flox, numba, cfgrib, eccodes, cdsapi, xeofs, scikit-learn, xskillscore, rioxarray, rasterio, obstore, s3fs, polars, duckdb, pyarrow, pyyaml and python-dotenv. Reported versions: Python 3.12.16, ecCodes API 2.51.0, rasterio GDAL 3.12.2. That import raises three `SyntaxWarning: invalid escape sequence '\i'` lines from `properscoring`, a dependency of xskillscore. They come from that package's docstrings and have no effect.

Resolved versions of the main packages: xarray 2026.12.0, dask 2026.11.0, zarr 3.4.2, numpy 2.5.5, pandas 3.1.2, xeofs 3.0.13, scikit-learn 1.10.0, xskillscore 0.0.29, rioxarray 0.23.0, rasterio 1.5.2, polars 2.2.0, duckdb 2.0.1, pyarrow 27.0.0, pytest 9.2.0, ruff 0.17.8.

`.gitignore` was checked with `git check-ignore -v --no-index`:

| Path | Result |
| --- | --- |
| `data/x.zarr` | ignored by `/data/` |
| `.venv/x` | ignored by `.venv/` |
| `.env` | ignored by `.env` |
| `foo.nc` | ignored by `*.nc` |
| `tests/data/sample.nc` | not ignored (`!tests/data/**`) |
| `tests/data/s.zarr/zarr.json` | not ignored (`!tests/data/**`) |
| `src/seasonal/data/chirps.py` | not ignored |

## 4. Deviations from the methodology

Checked against `docs/methodology.md` section by section and against CLAUDE.md. Phase 0 touches only "Packages, file formats and caching" (the environment) and the Development plan; the other sections are not in scope for this phase.

1. **`.gitignore` uses `/data/`, not `data/`.** A plain `data/` would also ignore `tests/data/` (which must be committed) and `src/seasonal/data/` (source code). `/data/` ignores only the top-level folder, as intended. Agreed before implementation.
2. **Repository root.** The CLAUDE.md layout is drawn under `seasonal-forecast/`. The existing folder `d:\seasonal_forecast_system` is used as the root instead; no nested folder was created.
3. **uv is run as `python -m uv`.** `pip install uv` put the executable in a folder that is not on PATH. The commands are otherwise exactly those in CLAUDE.md.
4. **One smoke test instead of an empty suite.** "Done when" says pytest runs clean on an empty test suite. With zero tests pytest exits with code 5, so one import test was added. Agreed before implementation.

## 5. Open questions

1. Ethiopia's domain bounds for `config/domains.yaml` are not given in the methodology. They are needed by phase 2 at the latest.
2. When to move `actions/checkout` and `astral-sh/setup-uv` to versions that run on Node.js 24. Not urgent: the current versions still run.

## 6. Not done

- `config/domains.yaml`, `config/seasons.yaml`, `config/predictors.yaml` and `src/seasonal/config.py` are not written; they are left for phase 1 and 2.
- `api/main.py` and `api/requirements.txt` are not written; they belong to phase 5.
- `.github/workflows/monthly_forecast.yml` is not written; it belongs to phase 8.
- `.env` has not been created.
